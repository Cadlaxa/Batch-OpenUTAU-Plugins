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

namespace AutoNormalize;

public class SymbolDef {
    public string symbol { get; set; }
    public string type { get; set; }
}

public class ValueDef {
    public string type { get; set; }
    public float value { get; set; }
}

public class SpecificValueDef {
    public string alias { get; set; }
    public float value { get; set; }
}

public class PhonemeConfig {
    public bool use_vol { get; set; } = false;
    public List<SymbolDef> symbols { get; set; } = new List<SymbolDef>();
    public List<ValueDef> values { get; set; } = new List<ValueDef>();
    public List<SpecificValueDef> specific_values { get; set; } = new List<SpecificValueDef>();
}

public class AutoNormalizePFlag : BatchEdit {
    public virtual string Name => "Batch Auto Normalize (P Flag) v1.2";

    private PhonemeConfig LoadConfig(string path) {
        if (!File.Exists(path)) return null;
        try {
            var yaml = File.ReadAllText(path);
            var deserializer = new DeserializerBuilder()
                .IgnoreUnmatchedProperties()
                .WithNamingConvention(UnderscoredNamingConvention.Instance)
                .Build();
            return deserializer.Deserialize<PhonemeConfig>(yaml);
        } catch (Exception ex) {
            Log.Error(ex, $"[AutoNormalize] YAML Parsing Error in file: {path}");
            return null;
        }
    }

    // Strips Voicebank-specific prefixes (like "_") and suffixes (like "C4", "_Power")
    private string GetPureAlias(string rawAlias, USinger singer) {
        if (string.IsNullOrWhiteSpace(rawAlias) || singer == null || singer.Subbanks == null)
            return rawAlias;

        string cleanAlias = rawAlias;

        var suffixes = singer.Subbanks.Select(s => s.Suffix)
            .Where(s => !string.IsNullOrEmpty(s)).Distinct().OrderByDescending(s => s.Length).ToList();

        var prefixes = singer.Subbanks.Select(s => s.Prefix)
            .Where(s => !string.IsNullOrEmpty(s)).Distinct().OrderByDescending(s => s.Length).ToList();

        foreach (var suffix in suffixes) {
            if (cleanAlias.EndsWith(suffix)) {
                cleanAlias = cleanAlias.Substring(0, cleanAlias.Length - suffix.Length);
                break;
            }
        }

        foreach (var prefix in prefixes) {
            if (cleanAlias.StartsWith(prefix)) {
                cleanAlias = cleanAlias.Substring(prefix.Length);
                break;
            }
        }

        int lastSpaceIndex = cleanAlias.LastIndexOf(' ');
        if (lastSpaceIndex != -1) {
            string possibleAlt = cleanAlias.Substring(lastSpaceIndex + 1);
            if (int.TryParse(possibleAlt, out _)) {
                cleanAlias = cleanAlias.Substring(0, lastSpaceIndex);
            }
        }

        cleanAlias = System.Text.RegularExpressions.Regex.Replace(cleanAlias, @"\d+", "");
        cleanAlias = System.Text.RegularExpressions.Regex.Replace(cleanAlias, @"\s+", " ");

        return cleanAlias.Trim();
    }

    // Checks specific_values prior to standard evaluation logic
    private float? GetSpecificValue(string rawAlias, string cleanAlias, PhonemeConfig config) {
        if (config == null || config.specific_values == null) return null;

        // 1. Try whole exact match (including suffix/prefix)
        var exactSpecific = config.specific_values.FirstOrDefault(x => string.Equals(x.alias, rawAlias, StringComparison.Ordinal));
        if (exactSpecific != null) return exactSpecific.value;

        // 2. Fallback: Try cleaned alias match (old method)
        var cleanSpecific = config.specific_values.FirstOrDefault(x => string.Equals(x.alias, cleanAlias, StringComparison.Ordinal));
        if (cleanSpecific != null) return cleanSpecific.value;

        return null;
    }

    private bool CheckIfVC(string cleanAlias, PhonemeConfig config) {
        if (string.IsNullOrWhiteSpace(cleanAlias) || config == null) return false;

        var parts = cleanAlias.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries);

        // Strip leading boundary/ending symbols (like '-' in '- a')
        var coreParts = parts.Where(p => GetSymbolType(p, config) != "ending").ToList();
        if (coreParts.Count < 2) return false;

        string firstType = GetSymbolType(coreParts[0], config);
        string lastType = GetSymbolType(coreParts[coreParts.Count - 1], config);

        return firstType == "vowel" && lastType != "vowel";
    }

    private string GetSymbolType(string sym, PhonemeConfig config) {
        return config?.symbols?.FirstOrDefault(x => string.Equals(x.symbol.Trim(), sym.Trim(), StringComparison.Ordinal))?.type;
    }

    private float? GetTypeValue(string type, PhonemeConfig config) {
        if (string.IsNullOrEmpty(type)) return null;
        return config?.values?.FirstOrDefault(x => string.Equals(x.type.Trim(), type.Trim(), StringComparison.OrdinalIgnoreCase))?.value;
    }

    public PhonemeConfig LoadEffectiveConfig(USinger singer) {
        string pluginDir = PathManager.Inst.PluginsPath;
        string defaultConfigPath = Path.Combine(pluginDir, "normalize-config.yaml");

        if (!File.Exists(defaultConfigPath)) {
            try {
                string[] searchResults = Directory.GetFiles(pluginDir, "normalize-config.yaml", SearchOption.AllDirectories);
                if (searchResults.Length > 0) {
                    defaultConfigPath = searchResults[0];
                }
            } catch (Exception ex) {
                Log.Warning($"[AutoNormalize] Subfolder search failed: {ex.Message}");
            }
        }

        PhonemeConfig currentConfig = LoadConfig(defaultConfigPath) ?? new PhonemeConfig();

        if (singer != null && !string.IsNullOrEmpty(singer.Location)) {
            string singerConfigPath = Path.Combine(singer.Location, "normalize-config.yaml");
            var vbConfig = LoadConfig(singerConfigPath);
            if (vbConfig != null) {
                currentConfig = vbConfig;
            }
        }

        return currentConfig;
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

        PhonemeConfig currentConfig = LoadEffectiveConfig(singer);

        string targetExpression = currentConfig.use_vol ? "vol" : "norm";
        if (!doc.TryGetExpression(targetExpression, out _)) {
            Log.Error($"[AutoNormalize] Aborted: Expression '{targetExpression}' not found.");
            return;
        }

        // Gather resolved RenderPhones from WorkGraph, grouped by noteIndex
        var phonesByNoteIndex = new Dictionary<int, List<(int absPos, string phoneme)>>();
        if (AppSession.Current.WorkGraph.TryGetRenderPhrases(partId, out var phrases)) {
            foreach (var phrase in phrases) {
                foreach (var phone in phrase.phones) {
                    if (phone.noteIndex < 0) continue;
                    if (!phonesByNoteIndex.TryGetValue(phone.noteIndex, out var list)) {
                        list = new List<(int, string)>();
                        phonesByNoteIndex[phone.noteIndex] = list;
                    }
                    list.Add((phrase.position + phone.position, phone.phoneme));
                }
            }
        }

        float baseFallback = GetTypeValue("vowel", currentConfig) ?? 86f;
        var updatesByNoteId = new Dictionary<Guid, List<NoteExpressionDoc>>();

        foreach (int noteIndex in targetNoteIndices) {
            if (!phonesByNoteIndex.TryGetValue(noteIndex, out var notePhonemes) || notePhonemes.Count == 0) {
                continue;
            }

            notePhonemes.Sort((a, b) => a.absPos.CompareTo(b.absPos));

            var newExps = new List<NoteExpressionDoc>(notePhonemes.Count);
            for (int i = 0; i < notePhonemes.Count; i++) {
                string rawAlias = notePhonemes[i].phoneme;
                string cleanAlias = GetPureAlias(rawAlias, singer);

                float val;
                // Check Specific Values first (exact raw alias override)
                float? specificVal = GetSpecificValue(rawAlias, cleanAlias, currentConfig);
                if (specificVal.HasValue) {
                    val = specificVal.Value;
                }
                // If it is a VC, calculate the average between its symbols
                else if (CheckIfVC(cleanAlias, currentConfig)) {
                    var parts = cleanAlias.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries)
                        .Where(p => GetSymbolType(p, currentConfig) != "ending")
                        .ToArray();

                    string firstType = GetSymbolType(parts[0], currentConfig);
                    string lastType = GetSymbolType(parts[parts.Length - 1], currentConfig);

                    float prevValue = GetTypeValue(firstType, currentConfig) ?? baseFallback;
                    float nextValue = GetTypeValue(lastType, currentConfig) ?? baseFallback;

                    val = Math.Min(100f, (prevValue + nextValue) / 2f);
                }
                // 3. Standard priority logic fallback
                else {
                    val = GetStandardAliasValue(cleanAlias, currentConfig) ?? baseFallback;
                }

                newExps.Add(new NoteExpressionDoc(i, targetExpression, val));
            }

            updatesByNoteId[part.Notes[noteIndex].Id] = newExps;
        }

        if (updatesByNoteId.Count == 0) return;

        docManager.ExecuteDocEdit(current =>
            ProjectDocReducers.UpdateVoicePart(current, partId, vp => {
                var notes = vp.Notes.Select(n => {
                    if (!updatesByNoteId.TryGetValue(n.Id, out var replacement)) {
                        return n;
                    }
                    var kept = n.PhonemeExpressions.Where(e => e.Abbr != targetExpression).ToList();
                    kept.AddRange(replacement);
                    return n with { PhonemeExpressions = kept.ToImmutableArray() };
                }).ToImmutableArray();
                return vp with { Notes = notes };
            }),
            nameKey: "command.batch.plugin");
    }

    private float? GetStandardAliasValue(string cleanAlias, PhonemeConfig config) {
        if (string.IsNullOrWhiteSpace(cleanAlias) || config == null) return null;

        var parts = cleanAlias.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries);
        if (parts.Length == 0) return null;

        // 1. STRICT ENDING CHECK: Only apply ending value if the VERY LAST token in the alias is of type 'ending'
        string absoluteLastToken = parts[parts.Length - 1];
        if (GetSymbolType(absoluteLastToken, config) == "ending") {
            return GetTypeValue("ending", config);
        }

        // 2. Filter out any leading/boundary 'ending' symbols (e.g. '-' in '- a' or '- ta') for phoneme type evaluation
        var nonEndingParts = parts.Where(p => GetSymbolType(p, config) != "ending").ToList();
        if (nonEndingParts.Count == 0) return null;

        var validTypes = nonEndingParts
            .Select(p => GetSymbolType(p, config))
            .Where(t => t != null)
            .ToList();

        if (validTypes.Count == 0) return null;

        string firstType = validTypes[0];
        string lastType = validTypes[validTypes.Count - 1];

        if (lastType == "vowel") return GetTypeValue("vowel", config);
        if (firstType == "vowel") return GetTypeValue("vowel", config);

        return GetTypeValue(lastType, config);
    }
}
