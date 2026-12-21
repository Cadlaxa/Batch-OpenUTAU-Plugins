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

namespace AutoAltParam;

public class AutoContextualAltPlugin : BatchEdit {
    public virtual string Name => "Batch Auto Contextual Alts (v1.1)";

    private string GetPureAlias(string rawAlias, USinger singer) {
        if (string.IsNullOrWhiteSpace(rawAlias) || singer == null || singer.Subbanks == null)
            return rawAlias;

        string cleanAlias = rawAlias;

        // Strip Suffixes (e.g., "C4", "Power")
        var suffixes = singer.Subbanks.Select(s => s.Suffix)
            .Where(s => !string.IsNullOrEmpty(s)).Distinct().OrderByDescending(s => s.Length).ToList();

        foreach (var suffix in suffixes) {
            if (cleanAlias.EndsWith(suffix)) {
                cleanAlias = cleanAlias.Substring(0, cleanAlias.Length - suffix.Length);
                break;
            }
        }

        // Strip Prefixes
        var prefixes = singer.Subbanks.Select(s => s.Prefix)
            .Where(s => !string.IsNullOrEmpty(s)).Distinct().OrderByDescending(s => s.Length).ToList();

        foreach (var prefix in prefixes) {
            if (cleanAlias.StartsWith(prefix)) {
                cleanAlias = cleanAlias.Substring(prefix.Length);
                break;
            }
        }
        cleanAlias = System.Text.RegularExpressions.Regex.Replace(cleanAlias, @"\s*\d+$", "");

        return cleanAlias.Trim();
    }

    private bool TryGetMappedOtoAnyFormat(USinger singer, string baseAlias, int alt, int tone, string color, out UOto testOto) {
        testOto = null;
        var formats = alt == 0
            ? new[] { baseAlias }
            : new[] { $"{baseAlias}{alt}", $"{baseAlias} {alt}", $"{baseAlias}0{alt}" };

        foreach (var format in formats) {
            if (singer.TryGetMappedOto(format, tone, color, out testOto)) {
                return true;
            }
        }
        return false;
    }

    private string FormatForChunking(string cleanAlias, USinger singer) {
        if (string.IsNullOrEmpty(cleanAlias)) return "";

        string pure = cleanAlias.ToLower();
        pure = pure.Replace("-", "").Trim();
        pure = pure.Replace(" ", "_");
        while (pure.Contains("__")) pure = pure.Replace("__", "_");

        return pure;
    }

    private string MergeChunks(string left, string right) {
        if (string.IsNullOrEmpty(left)) return right;
        if (string.IsNullOrEmpty(right)) return left;

        var lParts = left.Split('_');
        var rParts = right.Split('_');

        // If the end of the left matches the start of the right, fuse them together!
        if (lParts.Length > 0 && rParts.Length > 0 && lParts.Last() == rParts.First()) {
            return left + "_" + string.Join("_", rParts.Skip(1));
        }

        return left + "_" + right;
    }

    private int FindBestAlt(string cleanAlias, string prevCleanAlias, string nextCleanAlias, UOto prevOto, USinger singer, int tone, string color, out UOto chosenOto) {
        chosenOto = null;
        string baseAlias = cleanAlias.ToLower();

        string prevChunk = FormatForChunking(prevCleanAlias, singer);
        string currChunk = FormatForChunking(cleanAlias, singer);
        string nextChunk = FormatForChunking(nextCleanAlias, singer);

        string prevWav = prevOto?.File;

        int bestAlt = 0;
        int highestScore = -1;

        for (int alt = 0; alt < 25; alt++) {
            if (TryGetMappedOtoAnyFormat(singer, baseAlias, alt, tone, color, out var testOto)) {
                string testWav = testOto.File;
                if (string.IsNullOrEmpty(testWav)) continue;

                int score = 0;

                // Create a padded, formatted version of the WAV filename
                string testWavNorm = Path.GetFileNameWithoutExtension(testWav).ToLower()
                    .Replace("-", "").Trim().Replace(" ", "_");
                while (testWavNorm.Contains("__")) testWavNorm = testWavNorm.Replace("__", "_");
                string paddedWav = $"_{testWavNorm}_";

                // Is the filename phonetic (has letters), or csv format (10.wav etc)
                bool isPhonetic = testWavNorm.Any(char.IsLetter);
                bool prevBaton = !string.IsNullOrEmpty(prevWav) && string.Equals(testWav, prevWav, StringComparison.OrdinalIgnoreCase);
                bool nextBaton = false;

                if (!string.IsNullOrEmpty(nextCleanAlias)) {
                    for (int nextAlt = 0; nextAlt < 25; nextAlt++) {
                        if (TryGetMappedOtoAnyFormat(singer, nextCleanAlias.ToLower(), nextAlt, tone, color, out var nextOto)) {
                            if (string.Equals(nextOto.File, testWav, StringComparison.OrdinalIgnoreCase)) {
                                nextBaton = true;
                                break;
                            }
                        }
                    }
                }

                if (isPhonetic) {
                    if (prevBaton) score += 40;
                    if (nextBaton) score += 40;
                } else {
                    if (prevBaton) score += 100;
                    if (nextBaton) score += 100;
                }

                // This guarantees the phonemes are actually next to each other in the filename, not just somewhere in the name
                string forwardOverlap = MergeChunks(currChunk, nextChunk);
                string backwardOverlap = MergeChunks(prevChunk, currChunk);

                if (!string.IsNullOrEmpty(forwardOverlap) && paddedWav.Contains($"_{forwardOverlap}_")) {
                    score += 150;
                }
                if (!string.IsNullOrEmpty(backwardOverlap) && paddedWav.Contains($"_{backwardOverlap}_")) {
                    score += 150;
                }

                if (!string.IsNullOrEmpty(nextChunk) && paddedWav.Contains($"_{nextChunk}_")) score += 30;
                if (!string.IsNullOrEmpty(prevChunk) && paddedWav.Contains($"_{prevChunk}_")) score += 30;
                if (!string.IsNullOrEmpty(currChunk) && paddedWav.Contains($"_{currChunk}_")) score += 20;

                // Lock in the highest score
                if (score > highestScore) {
                    highestScore = score;
                    bestAlt = alt;
                    chosenOto = testOto;
                }
            }
        }

        if (chosenOto == null) {
            TryGetMappedOtoAnyFormat(singer, baseAlias, 0, tone, color, out chosenOto);
        }
        return highestScore >= 0 ? bestAlt : 0;
    }

    public void Run(ProjectDoc doc, Guid partId, IReadOnlyList<Guid> selectedNoteIds, DocManager docManager) {
        if (!doc.TryGetVoicePart(partId, out var part) || part == null) return;

        var selectedSet = selectedNoteIds.Count > 0 ? new HashSet<Guid>(selectedNoteIds) : null;
        var targetNotes = new List<(int noteIndex, NoteDoc note)>();
        for (int idx = 0; idx < part.Notes.Length; idx++) {
            var n = part.Notes[idx];
            if (selectedSet == null || selectedSet.Contains(n.Id)) {
                targetNotes.Add((idx, n));
            }
        }
        if (targetNotes.Count == 0) return;

        // Process notes left-to-right across the timeline
        targetNotes.Sort((a, b) => a.note.Position.CompareTo(b.note.Position));

        var track = doc.GetTrackByNo(part.TrackNo);
        var singer = track != null && !string.IsNullOrEmpty(track.SingerId)
            ? SingerManager.Inst.GetSinger(track.SingerId)
            : null;

        if (singer == null || !singer.Loaded) return;

        string targetExpression = "alt";
        if (!doc.TryGetExpression(targetExpression, out _)) return;

        doc.TryGetExpression("clr", out var clrDesc);

        // Gather all resolved RenderPhones from WorkGraph in chronological order
        var allPhonemes = new List<(int absPos, int noteIndex, string phoneme)>();
        if (AppSession.Current.WorkGraph.TryGetRenderPhrases(partId, out var phrases)) {
            foreach (var phrase in phrases) {
                foreach (var phone in phrase.phones) {
                    if (phone.noteIndex < 0) continue;
                    allPhonemes.Add((phrase.position + phone.position, phone.noteIndex, phone.phoneme));
                }
            }
        }
        if (allPhonemes.Count == 0) return;

        allPhonemes.Sort((a, b) => a.absPos.CompareTo(b.absPos));

        // Map each noteIndex to its global indices in allPhonemes
        var globalIndicesByNote = new Dictionary<int, List<int>>();
        for (int g = 0; g < allPhonemes.Count; g++) {
            int nIdx = allPhonemes[g].noteIndex;
            if (!globalIndicesByNote.TryGetValue(nIdx, out var list)) {
                list = new List<int>();
                globalIndicesByNote[nIdx] = list;
            }
            list.Add(g);
        }

        int modifiedCount = 0;
        UOto previousOto = null;
        int lastGlobalIdx = -2;
        NoteDoc? lastNote = null;

        var updatesByNoteId = new Dictionary<Guid, List<NoteExpressionDoc>>();

        foreach (var (noteIndex, note) in targetNotes) {
            if (!globalIndicesByNote.TryGetValue(noteIndex, out var noteGlobalIndices) || noteGlobalIndices.Count == 0) {
                continue;
            }

            if (lastNote != null && note.Position > (lastNote.Position + lastNote.Duration)) {
                previousOto = null;
            }

            var newExps = new List<NoteExpressionDoc>(noteGlobalIndices.Count);

            for (int i = 0; i < noteGlobalIndices.Count; i++) {
                int globalIdx = noteGlobalIndices[i];
                string cleanAlias = GetPureAlias(allPhonemes[globalIdx].phoneme, singer);

                if (globalIdx != lastGlobalIdx + 1) {
                    previousOto = null;
                }

                if (cleanAlias.StartsWith("-")) {
                    previousOto = null;
                }

                string prevCleanAlias = (globalIdx > 0)
                    ? GetPureAlias(allPhonemes[globalIdx - 1].phoneme, singer)
                    : "";
                string nextCleanAlias = (globalIdx < allPhonemes.Count - 1)
                    ? GetPureAlias(allPhonemes[globalIdx + 1].phoneme, singer)
                    : "";

                if (cleanAlias.EndsWith("-") || cleanAlias.EndsWith("R")) {
                    nextCleanAlias = "";
                }

                if (prevCleanAlias.EndsWith("-") || prevCleanAlias.EndsWith("R")) {
                    previousOto = null;
                    prevCleanAlias = "";
                }

                string color = "";
                var clrExp = note.PhonemeExpressions.FirstOrDefault(e => e.Abbr == "clr" && e.Index == i);
                if (clrExp != null && clrDesc != null && clrDesc.Options != null) {
                    int clrIdx = (int)clrExp.Value;
                    if (clrIdx >= 0 && clrIdx < clrDesc.Options.Length) {
                        color = clrDesc.Options[clrIdx];
                    }
                }

                int bestAlt = FindBestAlt(cleanAlias, prevCleanAlias, nextCleanAlias, previousOto, singer, note.Tone, color, out UOto newOto);
                newExps.Add(new NoteExpressionDoc(i, targetExpression, bestAlt));

                previousOto = newOto;
                lastGlobalIdx = globalIdx;
            }

            updatesByNoteId[note.Id] = newExps;
            modifiedCount++;
            lastNote = note;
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

        Log.Information($"[AutoContextualAlt] Applied strict contextual alt mappings to {modifiedCount} notes.");
    }
}
