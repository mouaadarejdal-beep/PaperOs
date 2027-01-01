// Right to left (Arabic, Hebrew) or left to right, worked out from the words. The same rule is in paperos/direction.py.
const RTL = /[\p{Script=Arabic}\p{Script=Hebrew}\u0660-\u0669]/u;
export function isRtl(text) {
  const letters = text.match(/[\p{L}\u0660-\u0669]/gu) || [];
  return letters.filter((c) => RTL.test(c)).length > 0.4 * letters.length;
}
export const tableIsRtl = (rows) => isRtl(rows.flat().map((cell) => cell.text).join(" "));
