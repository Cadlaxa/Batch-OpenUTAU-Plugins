using System;
using System.Collections.Generic;
using System.Collections.Immutable;
using System.Linq;
using OpenUtau.Core;
using OpenUtau.Core.Doc;
using OpenUtau.Core.Editing;
using OpenUtau.Core.Execution;
using OpenUtau.Core.Render;
using OpenUtau.Core.Ustx;
using Serilog;

namespace TransferPitdToPitch;

public class BakePitchToPointsPlugin : BatchEdit {
    public virtual string Name => "Convert PITD to Pitch Points (High Density) v1.1";

    struct Point {
        public int X;
        public double Y;
        public PitchPointShape shape;
        public Point(int X, double Y, PitchPointShape shape = PitchPointShape.l) {
            this.X = X;
            this.Y = Y;
            this.shape = shape;
        }

        public Point ChangeShape(PitchPointShape shape) {
            return new Point(X, Y, shape);
        }
    }

    double deltaY(Point pt, Point lineStart, Point lineEnd, PitchPointShape shape) {
        return pt.Y - MusicMath.InterpolateShape(lineStart.X, lineEnd.X, lineStart.Y, lineEnd.Y, pt.X, shape);
    }

    PitchPointShape DetermineShape(Point start, Point middle, Point end) {
        if (start.Y == end.Y) {
            return PitchPointShape.l;
        }
        var k = (middle.Y - start.Y) / (end.Y - start.Y);
        if (k > 0.67) return PitchPointShape.o;
        if (k < 0.33) return PitchPointShape.i;
        return PitchPointShape.l;
    }

    List<Point> simplifyShape(List<Point> pointList, double epsilon) {
        if (pointList.Count <= 2) {
            var shortShape = DetermineShape(pointList[0], pointList[pointList.Count / 2], pointList[^1]);
            return new List<Point> { pointList[0].ChangeShape(shortShape), pointList[^1] };
        }

        var startPoint = pointList[0];
        var middlePoint = pointList[pointList.Count / 2];
        var endPoint = pointList[^1];
        var shape = DetermineShape(startPoint, middlePoint, endPoint);

        var dmax = 0.0;
        var index = 0;
        var end = pointList.Count - 1;

        for (var i = 1; i < end; i++) {
            var d = Math.Abs(deltaY(pointList[i], startPoint, endPoint, shape));
            if (d > dmax) {
                index = i;
                dmax = d;
            }
        }

        if (dmax > epsilon) {
            var recResults1 = simplifyShape(pointList.GetRange(0, index + 1), epsilon);
            var recResults2 = simplifyShape(pointList.GetRange(index, pointList.Count - index), epsilon);

            var results = new List<Point>(recResults1);
            results.RemoveAt(results.Count - 1);
            results.AddRange(recResults2);
            return results;
        } else {
            return new List<Point> { startPoint.ChangeShape(shape), endPoint };
        }
    }

    public static int LastIndexOfMin<T>(IList<T> self, Func<T, double> selector, int startIndex, int endIndex) {
        if (self == null) throw new ArgumentNullException(nameof(self));
        if (self.Count == 0) throw new ArgumentException("List is empty.", nameof(self));

        var min = selector(self[endIndex - 1]);
        int minIndex = endIndex - 1;

        for (int i = endIndex - 1; i >= startIndex; --i) {
            var value = selector(self[i]);
            if (value < min) {
                min = value;
                minIndex = i;
            }
        }
        return minIndex;
    }

    public void Run(ProjectDoc doc, Guid partId, IReadOnlyList<Guid> selectedNoteIds, DocManager docManager) {
        if (!doc.TryGetVoicePart(partId, out var part) || part == null) return;

        var timeAxis = doc.TimeAxis;
        const int pitchInterval = 5;

        var selectedSet = selectedNoteIds.Count > 0 ? new HashSet<Guid>(selectedNoteIds) : null;
        var targetNotes = part.Notes
            .Where(n => selectedSet == null || selectedSet.Contains(n.Id))
            .ToList();
        if (targetNotes.Count == 0) return;

        if (!AppSession.Current.WorkGraph.TryGetRenderPhrases(partId, out var allPhrases)) {
            return;
        }

        var positions = targetNotes.Select(n => n.Position + part.Position).ToHashSet();
        var phrases = allPhrases.Where(phrase =>
            phrase.notes.Any(n => positions.Contains(phrase.position + n.position)));

        var pitchPointsPerNote = new Dictionary<int, (int startAbs, int endAbs, List<PitchPointDoc> pitch)>();

        foreach (var phrase in phrases) {
            var pitchStart = -phrase.leading;
            var pitches = phrase.pitches;
            var points = Enumerable.Zip(
                Enumerable.Range(0, pitches.Length),
                pitches,
                (i, pitch) => new Point(pitchStart + i * pitchInterval, pitch)
            ).ToList();

            var mustIncludeIndices = phrase.notes
                .SelectMany(n => new[] {
                    n.position,
                    n.duration > 160 ? n.end - 80 : n.position + n.duration / 2
                })
                .Select(t => Math.Clamp((t - pitchStart) / pitchInterval, 0, points.Count - 1))
                .Prepend(0)
                .Append(points.Count - 1)
                .Distinct()
                .OrderBy(i => i)
                .ToList();

            points = mustIncludeIndices.Zip(mustIncludeIndices.Skip(1),
                    (a, b) => simplifyShape(points.GetRange(a, b - a + 1), 0.5))
                .SelectMany(chunk => chunk.Take(chunk.Count - 1))
                .Append(points[^1])
                .ToList();

            int idx = 0;
            var noteBoundaries = new int[phrase.notes.Length + 1];
            noteBoundaries[0] = 2;
            foreach (int i in Enumerable.Range(0, phrase.notes.Length)) {
                var note = phrase.notes[i];
                while (idx < points.Count && points[idx].X < note.end) {
                    idx++;
                }
                noteBoundaries[i + 1] = idx;
            }

            var adjustedBoundaries = new int[phrase.notes.Length + 1];
            adjustedBoundaries[0] = 2;
            foreach (int i in Enumerable.Range(0, phrase.notes.Length - 1)) {
                var note = phrase.notes[i];
                var notePitch = note.tone * 100;

                var zeroPoint = Enumerable.Range(0, Math.Max(0, noteBoundaries[i + 1] - noteBoundaries[i]))
                    .Select(j => noteBoundaries[i + 1] - 1 - j)
                    .Where(j => j > 0 && (points[j].Y - notePitch) * (points[j - 1].Y - notePitch) <= 0)
                    .DefaultIfEmpty(-1)
                    .First();

                if (zeroPoint != -1) {
                    adjustedBoundaries[i + 1] = zeroPoint + 1;
                } else if (noteBoundaries[i + 1] > noteBoundaries[i]) {
                    adjustedBoundaries[i + 1] = LastIndexOfMin(points, p => Math.Abs(p.Y - notePitch), noteBoundaries[i], noteBoundaries[i + 1]) + 2;
                } else {
                    adjustedBoundaries[i + 1] = noteBoundaries[i + 1];
                }
            }
            adjustedBoundaries[^1] = noteBoundaries[^1];

            foreach (int i in Enumerable.Range(0, phrase.notes.Length)) {
                var note = phrase.notes[i];
                int startI = Math.Clamp(adjustedBoundaries[i] - 2, 0, points.Count - 1);
                int endI = Math.Clamp(adjustedBoundaries[i + 1], startI, points.Count);
                int rangeCount = Math.Max(0, endI - startI);

                var pitch = points.GetRange(startI, rangeCount)
                    .Select(p => new PitchPointDoc(
                        (float)timeAxis.MsBetweenTickPos(note.position + part.Position, p.X + part.Position),
                        (float)(p.Y - note.tone * 100) / 10f,
                        p.shape))
                    .ToList();

                if (pitch.Count > 0) {
                    var last = pitch[^1];
                    pitch[^1] = last with { Y = 0f };
                }

                int endPointIdx = Math.Clamp(endI - 1, 0, points.Count - 1);
                pitchPointsPerNote[note.position + phrase.position - part.Position] = (
                    points[startI].X + phrase.position,
                    points[endPointIdx].X + phrase.position,
                    pitch);
            }
        }

        if (pitchPointsPerNote.Count == 0) return;

        var targetNoteIds = targetNotes.Select(n => n.Id).ToHashSet();

        docManager.ExecuteDocEdit(current =>
            ProjectDocReducers.UpdateVoicePart(current, partId, vp => {
                var clearRanges = new List<(int start, int end)>();

                var notes = vp.Notes.Select(n => {
                    if (!targetNoteIds.Contains(n.Id)) {
                        return n;
                    }

                    var updatedNote = n;
                    if (pitchPointsPerNote.TryGetValue(n.Position, out var data)) {
                        updatedNote = updatedNote with {
                            Pitch = updatedNote.Pitch with { Data = data.pitch.ToImmutableArray() }
                        };
                        clearRanges.Add((data.startAbs - vp.Position, data.endAbs - vp.Position));
                    }

                    if (updatedNote.Vibrato.Length > 0) {
                        updatedNote = updatedNote with {
                            Vibrato = updatedNote.Vibrato with { Length = 0f }
                        };
                    }

                    var keptExps = updatedNote.PhonemeExpressions
                        .Where(e => e.Abbr != "mod+")
                        .ToImmutableArray();
                    if (keptExps.Length != updatedNote.PhonemeExpressions.Length) {
                        updatedNote = updatedNote with { PhonemeExpressions = keptExps };
                    }

                    return updatedNote;
                }).ToImmutableArray();

                var curves = vp.Curves;
                if (clearRanges.Count > 0) {
                    int pitdIdx = -1;
                    for (int i = 0; i < curves.Length; i++) {
                        if (curves[i].Abbr == "pitd") {
                            pitdIdx = i;
                            break;
                        }
                    }

                    if (pitdIdx >= 0) {
                        var pitd = curves[pitdIdx];
                        var pts = pitd.Xs.Zip(pitd.Ys, (x, y) => (x, y)).ToList();

                        foreach (var (start, end) in clearRanges) {
                            pts.RemoveAll(p => p.x >= start && p.x <= end);
                            pts.Add((start, 0));
                            pts.Add((end, 0));
                        }

                        var cleaned = pts
                            .OrderBy(p => p.x)
                            .GroupBy(p => p.x)
                            .Select(g => g.Last())
                            .ToList();

                        curves = curves.SetItem(pitdIdx, pitd with {
                            Xs = cleaned.Select(p => p.x).ToImmutableArray(),
                            Ys = cleaned.Select(p => p.y).ToImmutableArray()
                        });
                    }
                }

                return vp with { Notes = notes, Curves = curves };
            }),
            nameKey: "command.batch.note");

        Log.Information("[TransferPitdToPitch] Converted using High-Density RDP.");
    }
}
