using System;
using System.Collections.Generic;
using System.Collections.Immutable;
using System.Linq;
using OpenUtau.Core;
using OpenUtau.Core.Doc;
using OpenUtau.Core.Editing;
using OpenUtau.Core.Ustx;
using Serilog;

namespace TransferPitchToPitd;

public class TransferPitchToPitdPlugin : BatchEdit {
    public virtual string Name => "Convert Pitch & Vibrato to PITD and DYN v1.1";

    private double GetShapeWeight(double t, PitchPointShape shape) {
        switch (shape) {
            case PitchPointShape.i: return 1.0 - Math.Cos(t * Math.PI / 2.0);
            case PitchPointShape.o: return Math.Sin(t * Math.PI / 2.0);
            case PitchPointShape.io: return 0.5 * (1.0 - Math.Cos(t * Math.PI));
            case PitchPointShape.l:
            default: return t;
        }
    }

    private static int SampleCurve(ImmutableArray<int> xs, ImmutableArray<int> ys, int x, int defaultVal = 0) {
        if (xs.Length == 0 || ys.Length == 0) return defaultVal;
        if (x <= xs[0]) return ys[0];
        if (x >= xs[^1]) return ys[^1];

        int idx = xs.BinarySearch(x);
        if (idx >= 0) return ys[idx];

        int right = ~idx;
        int left = right - 1;
        int dx = xs[right] - xs[left];
        if (dx == 0) return ys[left];

        double t = (double)(x - xs[left]) / dx;
        return (int)Math.Round(ys[left] + (ys[right] - ys[left]) * t);
    }

    public void Run(ProjectDoc doc, Guid partId, IReadOnlyList<Guid> selectedNoteIds, DocManager docManager) {
        if (!doc.TryGetVoicePart(partId, out var part) || part == null) return;

        var selectedSet = selectedNoteIds.Count > 0 ? new HashSet<Guid>(selectedNoteIds) : null;
        var targetNotes = part.Notes
            .Where(n => selectedSet == null || selectedSet.Contains(n.Id))
            .ToList();
        if (targetNotes.Count == 0) return;

        if (!doc.TryGetExpression("pitd", out _)) {
            Log.Error("[TransferPitchToPitd] Could not find PITD expression.");
            return;
        }

        bool hasDynDesc = doc.TryGetExpression("dyn", out _);
        var existingPitd = part.Curves.FirstOrDefault(c => c.Abbr == "pitd");
        var existingDyn = part.Curves.FirstOrDefault(c => c.Abbr == "dyn");

        var tempXs = existingPitd != null ? existingPitd.Xs.ToList() : new List<int>();
        var tempYs = existingPitd != null ? existingPitd.Ys.ToList() : new List<int>();
        var dynOrigXs = existingDyn != null ? existingDyn.Xs : ImmutableArray<int>.Empty;
        var dynOrigYs = existingDyn != null ? existingDyn.Ys : ImmutableArray<int>.Empty;
        var tempDynXs = (existingDyn != null || hasDynDesc) ? dynOrigXs.ToList() : null;
        var tempDynYs = (existingDyn != null || hasDynDesc) ? dynOrigYs.ToList() : null;

        const int sampleInterval = 1;
        var timeAxis = doc.TimeAxis;
        bool anyDynModified = false;

        foreach (var note in targetNotes) {
            double noteStartMs = timeAxis.TickPosToMsPos(note.Position);
            double noteEndMs = timeAxis.TickPosToMsPos(note.Position + note.Duration);
            double noteMs = noteEndMs - noteStartMs;

            float minMs = -40f;
            float maxMs = (float)noteMs + 40f;

            if (note.Pitch.Data.Length > 0) {
                minMs = Math.Min(minMs, note.Pitch.Data.Min(p => p.X));
                maxMs = Math.Max(maxMs, note.Pitch.Data.Max(p => p.X));
            }

            int startTick = timeAxis.MsPosToTickPos(noteStartMs + minMs);
            int endTick = timeAxis.MsPosToTickPos(noteStartMs + maxMs);

            double vLengthMs = noteMs * (note.Vibrato.Length / 100.0);
            double vStartMs = noteMs - vLengthMs;
            bool hasVolLink = tempDynXs != null && note.Vibrato.Length > 0 && note.Vibrato.VolLink != 0;

            for (int i = tempXs.Count - 1; i >= 0; i--) {
                if (tempXs[i] >= startTick && tempXs[i] <= endTick) {
                    tempXs.RemoveAt(i);
                    tempYs.RemoveAt(i);
                }
            }

            if (hasVolLink) {
                anyDynModified = true;
                for (int i = tempDynXs.Count - 1; i >= 0; i--) {
                    if (tempDynXs[i] >= startTick && tempDynXs[i] <= endTick) {
                        tempDynXs.RemoveAt(i);
                        tempDynYs.RemoveAt(i);
                    }
                }
            }

            var sortedPitches = note.Pitch.Data.Length > 1
                ? note.Pitch.Data.OrderBy(p => p.X).ToList()
                : null;
            var prevNote = part.Notes.LastOrDefault(n => n.Position < note.Position);

            for (int t = startTick; t <= endTick; t += sampleInterval) {
                double currentMs = timeAxis.TickPosToMsPos(t) - noteStartMs;

                float currentY = 0;
                if (sortedPitches != null) {
                    if (currentMs <= sortedPitches[0].X) {
                        currentY = sortedPitches[0].Y;
                    } else if (currentMs >= sortedPitches[^1].X) {
                        currentY = sortedPitches[^1].Y;
                    } else {
                        for (int i = 0; i < sortedPitches.Count - 1; i++) {
                            var p1 = sortedPitches[i];
                            var p2 = sortedPitches[i + 1];
                            if (currentMs >= p1.X && currentMs <= p2.X) {
                                double ratio = (currentMs - p1.X) / (p2.X - p1.X);
                                currentY = (float)(p1.Y + (p2.Y - p1.Y) * GetShapeWeight(ratio, p1.Shape));
                                break;
                            }
                        }
                    }
                }

                float pitchCents = currentY * 10f;
                if (currentMs < 0 && prevNote != null) {
                    float diffCents = (note.Tone - prevNote.Tone) * 100f;
                    if (currentMs <= -25) {
                        pitchCents += diffCents;
                    } else {
                        double ratio = (currentMs - (-25)) / 25.0;
                        double weight = 0.5 * (1.0 - Math.Cos(ratio * Math.PI));
                        pitchCents += diffCents * (float)(1.0 - weight);
                    }
                }

                float vibratoCents = 0;
                float dynVibrato = 0;
                if (note.Vibrato.Length > 0 && note.Vibrato.Period > 0 && currentMs >= vStartMs && currentMs <= noteMs) {
                    double vt = currentMs - vStartMs;
                    double env = 1.0;
                    double inMs = vLengthMs * (note.Vibrato.In / 100.0);
                    double outMs = vLengthMs * (note.Vibrato.Out / 100.0);

                    if (inMs > 0 && vt < inMs) env = vt / inMs;
                    else if (outMs > 0 && vt > vLengthMs - outMs) env = (vLengthMs - vt) / outMs;

                    double phaseOffset = 2 * Math.PI * (note.Vibrato.Shift / 100.0);
                    double pureSine = env * Math.Sin(2 * Math.PI * (vt / note.Vibrato.Period) + phaseOffset);
                    vibratoCents = (float)(note.Vibrato.Depth * pureSine + env * note.Vibrato.Depth * (note.Vibrato.Drift / 100.0));
                    if (hasVolLink) dynVibrato = (float)(note.Vibrato.VolLink * pureSine * 0.6);
                }

                tempXs.Add(t);
                tempYs.Add((int)Math.Round(pitchCents + vibratoCents));
                if (hasVolLink) {
                    tempDynXs.Add(t);
                    tempDynYs.Add((int)Math.Round(SampleCurve(dynOrigXs, dynOrigYs, t) + dynVibrato));
                }
            }
        }

        var sortedPitd = tempXs.Zip(tempYs, (x, y) => (x, y))
            .OrderBy(item => item.x)
            .DistinctBy(i => i.x)
            .ToList();
        var finalPitdXs = sortedPitd.Select(i => i.x).ToImmutableArray();
        var finalPitdYs = sortedPitd.Select(i => i.y).ToImmutableArray();

        ImmutableArray<int>? finalDynXs = null;
        ImmutableArray<int>? finalDynYs = null;
        if (anyDynModified && tempDynXs != null) {
            var sortedDyn = tempDynXs.Zip(tempDynYs, (x, y) => (x, y))
                .OrderBy(item => item.x)
                .DistinctBy(i => i.x)
                .ToList();
            finalDynXs = sortedDyn.Select(i => i.x).ToImmutableArray();
            finalDynYs = sortedDyn.Select(i => i.y).ToImmutableArray();
        }

        var targetIds = targetNotes.Select(n => n.Id).ToHashSet();
        var resetPitchData = ImmutableArray.Create(
            new PitchPointDoc(-25f, 0f, PitchPointShape.io),
            new PitchPointDoc(0f, 0f, PitchPointShape.io));

        docManager.ExecuteDocEdit(current =>
            ProjectDocReducers.UpdateVoicePart(current, partId, vp => {
                var notes = vp.Notes.Select(n => {
                    if (!targetIds.Contains(n.Id)) return n;
                    return n with {
                        Pitch = n.Pitch with { Data = resetPitchData },
                        Vibrato = n.Vibrato with { Length = 0f, Depth = 0f, VolLink = 0f }
                    };
                }).ToImmutableArray();

                var curvesList = vp.Curves.ToList();

                int pitdIdx = curvesList.FindIndex(c => c.Abbr == "pitd");
                var newPitd = pitdIdx >= 0
                    ? curvesList[pitdIdx] with { Xs = finalPitdXs, Ys = finalPitdYs }
                    : new CurveDoc("pitd", finalPitdXs, finalPitdYs);
                if (pitdIdx >= 0) curvesList[pitdIdx] = newPitd;
                else curvesList.Add(newPitd);

                if (finalDynXs.HasValue && finalDynYs.HasValue) {
                    int dynIdx = curvesList.FindIndex(c => c.Abbr == "dyn");
                    var newDyn = dynIdx >= 0
                        ? curvesList[dynIdx] with { Xs = finalDynXs.Value, Ys = finalDynYs.Value }
                        : new CurveDoc("dyn", finalDynXs.Value, finalDynYs.Value);
                    if (dynIdx >= 0) curvesList[dynIdx] = newDyn;
                    else curvesList.Add(newDyn);
                }

                return vp with { Notes = notes, Curves = curvesList.ToImmutableArray() };
            }),
            nameKey: "command.batch.transfer_pitch_to_pitd");

        Log.Information("[TransferPitchToPitd] High-precision transfer with accurate note transition correction.");
    }
}
