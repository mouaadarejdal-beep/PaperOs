// Several photos, one document. The photos are read one after the other (the free Gemini tier allows few requests a
// minute), so the user sees how far it is; a photo that failed gets a second chance at the end.
const NOTEBOOK = 5; // from this many photos on, a clean document is more useful than a copy of every sheet (pipeline.NOTEBOOK)

// `readOne(file)` answers like /api/read or throws; `progress(done, file, again)` is called before every photo.
// Returns null when `wanted()` turns false: the user moved on.
export async function readAll(files, readOne, progress, wanted) {
  const answers = files.map(() => null), problems = files.map(() => "");
  for (const again of [false, true]) {
    if (again && answers.every((a) => !a)) break; // nothing worked: trying again would only take longer
    for (const [i, file] of files.entries()) {
      if (answers[i] || !wanted()) continue;
      progress(i, file, again);
      try {
        answers[i] = await readOne(file);
      } catch (error) {
        problems[i] = error.message;
      }
    }
  }
  if (!wanted()) return null;
  if (answers.every((a) => !a)) throw new Error(problems.find(Boolean) || "None of the photos could be read.");
  return files.length === 1 ? { images: [answers[0].image], document: answers[0].document, formats: answers[0].formats } : join(answers, problems);
}

export function join(answers, problems) {
  const images = [], sheets = [], parts = [], warnings = [];
  answers.forEach((answer, i) => {
    if (!answer) return void warnings.push(`Photo ${i + 1} could not be read: ${problems[i]}`);
    const page = images.length, { document: doc } = answer;
    images.push(answer.image);
    sheets.push(answer.size);
    warnings.push(...doc.warnings.map((w) => `Photo ${i + 1}: ${w}`));
    if (doc.type === "mixed") parts.push(...doc.parts.map((p) => ({ ...p, page })));
    else parts.push({ ...doc, warnings: [], page, box: answer.box });
  });
  return { images, formats: answers.find(Boolean).formats,
    document: { type: "mixed", parts, warnings, sheets, arrange: images.length >= NOTEBOOK ? "clean" : "paper" } };
}
