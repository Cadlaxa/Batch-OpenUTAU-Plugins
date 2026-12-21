using System;
using System.Collections.Generic;
using System.Collections.Immutable;
using System.Linq;
using System.Reflection.Metadata;
using System.Security.Cryptography;
using OpenUtau.Core;
using OpenUtau.Core.Doc;
using OpenUtau.Core.Editing;
using OpenUtau.Core.Execution;
using OpenUtau.Core.Ustx;
using Serilog;

namespace SimplifyPitchPoints;

public class SimplifyPitchPointsPlugin : BatchEdit {
    public virtual string Name => "Simplify Pitch Points (Ease in/out) v1.1";

    private List<PitchPointDoc> SimplifyDP(IReadOnlyList<PitchPointDoc> points, float epsilon) {
        if (points.Count <= 2) return points.ToList();

        double maxError = 0;
        int maxIndex = 0;

        float x1 = points[0].X;
        float y1 = points[0].Y;
        float x2 = points[^1].X;
        float y2 = points[^1].Y;

        for (int i = 1; i < points.Count - 1; i++) {
            float x0 = points[i].X;
            float y0 = points[i].Y;

            float yInt = x2 == x1
                ? y1
                : y1 + (x0 - x1) * (y2 - y1) / (x2 - x1);

            double error = Math.Abs(y0 - yInt);
            if (error > maxError) {
                maxError = error;
                maxIndex = i;
            }
        }

        if (maxError > epsilon) {
            var left = SimplifyDP(points.Take(maxIndex + 1).ToList(), epsilon);
            var right = SimplifyDP(points.Skip(maxIndex).ToList(), epsilon);

            left.RemoveAt(left.Count - 1);
            left.AddRange(right);
            return left;
        } else {
            return new List<PitchPointDoc> { points[0], points[^1] };
        }
    }

    public void Run(ProjectDoc doc, Guid partId, IReadOnlyList<Guid> selectedNoteIds, DocManager docManager) {
        if (!doc.TryGetVoicePart(partId, out var part) || part == null) return;

        var selectedSet = selectedNoteIds.Count > 0 ? new HashSet<Guid>(selectedNoteIds) : null;
        var targetNotes = part.Notes
            .Where(n => selectedSet == null || selectedSet.Contains(n.Id))
            .ToList();
        if (targetNotes.Count == 0) return;

        const float toleranceEpsilon = 2f;
        var pendingChanges = new Dictionary<Guid, ImmutableArray<PitchPointDoc>>();

        foreach (var note in targetNotes) {
            if (note.Pitch.Data.Length > 2) {
                var simplified = SimplifyDP(note.Pitch.Data, toleranceEpsilon);
                if (simplified.Count < note.Pitch.Data.Length) {
                    pendingChanges[note.Id] = simplified
                        .Select(p => new PitchPointDoc(p.X, p.Y, PitchPointShape.io))
                        .ToImmutableArray();
                }
            }
        }

        if (pendingChanges.Count == 0) {
            Log.Information("[SimplifyPitchPoints] No pitch points needed simplification.");
            return;
        }

        docManager.ExecuteDocEdit(current =>
            ProjectDocReducers.UpdateVoicePart(current, partId, vp => {
                var notes = vp.Notes.Select(n => {
                    if (!pendingChanges.TryGetValue(n.Id, out var newPoints)) {
                        return n;
                    }
                    return n with { Pitch = n.Pitch with { Data = newPoints } };
                }).ToImmutableArray();
                return vp with { Notes = notes };
            }),
            nameKey: "command.batch.simplify_pitch");

        Log.Information($"[SimplifyPitchPoints] Successfully simplified pitch points on {pendingChanges.Count} notes.");
    }
}
