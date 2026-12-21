using System;
using System.Collections.Generic;
using System.Collections.Immutable;
using System.IO;
using System.Linq;
using OpenUtau.Core;
using OpenUtau.Core.Doc;
using OpenUtau.Core.Editing;
using OpenUtau.Core.Execution;
using OpenUtau.Core.Render;
using OpenUtau.Core.Ustx;
using Serilog;
using YamlDotNet.Serialization;
using YamlDotNet.Serialization.NamingConventions;

namespace SingersExpression;

public class ExpressionDef {
    public string name { get; set; }
    public string abbr { get; set; }
    public string type { get; set; }
    public float min { get; set; }
    public float max { get; set; }
    public float default_value { get; set; }
    public bool is_flag { get; set; }
    public string flag { get; set; }
    public List<string> options { get; set; }
}

public class ExpressionsConfig {
    public Dictionary<string, ExpressionDef> expressions { get; set; } = new Dictionary<string, ExpressionDef>();
}

public class SingersExpressionPlugin : BatchEdit {
    public virtual string Name => "Load Singer Expressions v1.1";

    private ExpressionsConfig LoadConfig(string path) {
        if (!File.Exists(path)) return null;
        try {
            var yaml = File.ReadAllText(path);
            var deserializer = new DeserializerBuilder()
                .IgnoreUnmatchedProperties()
                .WithNamingConvention(UnderscoredNamingConvention.Instance)
                .Build();
            return deserializer.Deserialize<ExpressionsConfig>(yaml);
        } catch (Exception ex) {
            Log.Error(ex, $"[SingersExpression] YAML Parsing Error in file: {path}");
            return null;
        }
    }

    public void Run(ProjectDoc doc, Guid partId, IReadOnlyList<Guid> selectedNoteIds, DocManager docManager) {
        if (!doc.TryGetVoicePart(partId, out var part) || part == null) return;

        var selectedSet = selectedNoteIds.Count > 0 ? new HashSet<Guid>(selectedNoteIds) : null;
        var targetNoteIndices = new List<int>();
        for (int idx = 0; idx < part.Notes.Length; idx++) {
            if (selectedSet == null || selectedSet.Contains(part.Notes[idx].Id)) {
                targetNoteIndices.Add(idx);
            }
        }
        if (targetNoteIndices.Count == 0) return;

        var track = doc.GetTrackByNo(part.TrackNo);
        var singer = track != null && !string.IsNullOrEmpty(track.SingerId)
            ? SingerManager.Inst.GetSinger(track.SingerId)
            : null;

        ExpressionsConfig currentConfig = null;

        // Try to load from the Voicebank's folder first
        if (singer != null && !string.IsNullOrEmpty(singer.Location)) {
            string singerConfigPath = Path.Combine(singer.Location, "expressions.yaml");
            currentConfig = LoadConfig(singerConfigPath);
        }

        // FALLBACK: If Voicebank doesn't have it, scan the Plugins folder and subfolders
        if (currentConfig == null || currentConfig.expressions == null || currentConfig.expressions.Count == 0) {
            string pluginDir = PathManager.Inst.PluginsPath;
            string fallbackPath = Path.Combine(pluginDir, "expressions.yaml");

            if (!File.Exists(fallbackPath)) {
                try {
                    string[] searchResults = Directory.GetFiles(pluginDir, "expressions.yaml", SearchOption.AllDirectories);
                    if (searchResults.Length > 0) {
                        fallbackPath = searchResults[0];
                    }
                } catch (Exception ex) {
                    Log.Warning($"[SingersExpression] Subfolder search failed: {ex.Message}");
                }
            }

            currentConfig = LoadConfig(fallbackPath);
        }

        if (currentConfig == null || currentConfig.expressions == null || currentConfig.expressions.Count == 0) {
            return;
        }

        // Build updated/new ExpressionDescriptorDoc entries
        var newDescriptors = new Dictionary<string, ExpressionDescriptorDoc>();
        var phonemeExpressionsToApply = new List<(string abbr, float defaultValue)>();

        foreach (var kvp in currentConfig.expressions) {
            var expr = kvp.Value;
            string abbr = expr.abbr ?? kvp.Key;

            UExpressionType expType = UExpressionType.Numerical;
            if (string.Equals(expr.type, "Options", StringComparison.OrdinalIgnoreCase)) {
                expType = UExpressionType.Options;
            } else if (string.Equals(expr.type, "Curve", StringComparison.OrdinalIgnoreCase)) {
                expType = UExpressionType.Curve;
            }

            bool hasExisting = doc.TryGetExpression(abbr, out var existing);

            var options = (expr.options != null && expr.options.Count > 0)
                ? expr.options.ToImmutableArray()
                : (hasExisting && !existing.Options.IsDefault
                    ? existing.Options
                    : ImmutableArray<string>.Empty);

            var descriptor = new ExpressionDescriptorDoc(
                Name: expr.name,
                Abbr: abbr,
                Type: expType,
                Min: expr.min,
                Max: expr.max,
                DefaultValue: expr.default_value,
                CustomDefaultValue: hasExisting ? existing.CustomDefaultValue : expr.default_value,
                IsFlag: expr.is_flag,
                Flag: expr.flag ?? string.Empty,
                Options: options,
                SkipOutputIfDefault: hasExisting ? existing.SkipOutputIfDefault : false);

            newDescriptors[abbr] = descriptor;

            if (!doc.TryGetExpression(abbr, out _)) {
                Log.Information($"[SingersExpression] Registered new expression: {expr.name} ({abbr})");
            }

            if (expType != UExpressionType.Curve) {
                phonemeExpressionsToApply.Add((abbr, expr.default_value));
            }
        }

        // Gather resolved phoneme counts from WorkGraph, grouped by noteIndex
        var phoneCountsByNoteIndex = new Dictionary<int, int>();
        if (AppSession.Current.WorkGraph.TryGetRenderPhrases(partId, out var phrases)) {
            foreach (var phrase in phrases) {
                foreach (var phone in phrase.phones) {
                    if (phone.noteIndex < 0) continue;
                    phoneCountsByNoteIndex[phone.noteIndex] =
                        phoneCountsByNoteIndex.TryGetValue(phone.noteIndex, out int count) ? count + 1 : 1;
                }
            }
        }

        var replacedAbbrs = new HashSet<string>(phonemeExpressionsToApply.Select(e => e.abbr));
        var updatesByNoteId = new Dictionary<Guid, List<NoteExpressionDoc>>();
        int modifiedCount = 0;

        foreach (int noteIndex in targetNoteIndices) {
            if (!phoneCountsByNoteIndex.TryGetValue(noteIndex, out int phoneCount) || phoneCount == 0) {
                continue;
            }

            var newExps = new List<NoteExpressionDoc>(phoneCount * phonemeExpressionsToApply.Count);
            foreach (var (abbr, defaultValue) in phonemeExpressionsToApply) {
                for (int i = 0; i < phoneCount; i++) {
                    newExps.Add(new NoteExpressionDoc(i, abbr, defaultValue));
                }
            }

            if (newExps.Count > 0) {
                updatesByNoteId[part.Notes[noteIndex].Id] = newExps;
                modifiedCount++;
            }
        }

        docManager.ExecuteDocEdit(current => {
            var expressionsList = current.Expressions.ToList();
            foreach (var (abbr, descriptor) in newDescriptors) {
                int idx = expressionsList.FindIndex(kv => kv.Key == abbr);
                var pair = new KeyValuePair<string, ExpressionDescriptorDoc>(abbr, descriptor);
                if (idx >= 0) {
                    expressionsList[idx] = pair;
                } else {
                    expressionsList.Add(pair);
                }
            }
            var updated = current with { Expressions = expressionsList.ToImmutableArray() };

            if (updatesByNoteId.Count == 0) {
                return updated;
            }

            return ProjectDocReducers.UpdateVoicePart(updated, partId, vp => {
                var notes = vp.Notes.Select(n => {
                    if (!updatesByNoteId.TryGetValue(n.Id, out var replacement)) {
                        return n;
                    }
                    var kept = n.PhonemeExpressions.Where(e => !replacedAbbrs.Contains(e.Abbr)).ToList();
                    kept.AddRange(replacement);
                    return n with { PhonemeExpressions = kept.ToImmutableArray() };
                }).ToImmutableArray();
                return vp with { Notes = notes };
            });
        }, nameKey: "command.batch.plugin");

        Log.Information($"[SingersExpression] Updated {newDescriptors.Count} expressions and applied defaults to {modifiedCount} notes.");
    }
}
