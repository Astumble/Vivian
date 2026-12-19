import content from "../content/archives.json" with { type: "json" };
import { catalog } from "./vivian-projects";

export interface ArchiveRecord {
  id: string;
  title: string;
  en: string;
  department: string;
  category: string;
  date: string;
  lead: string;
  clearance: string;
  abstract: string;
  findings: string[];
  source: string;
}

export const archiveColumns = catalog ? ["本地项目"] : content.columns;
export const categories = ["全部档案", ...(catalog ? archiveColumns : content.categories)];
export const records: ArchiveRecord[] = catalog ? catalog.projects.map((project, i) => ({
  id: "X-" + String(i + 1).padStart(3, "0"),
  title: project.title, en: project.title, category: archiveColumns[0],
  department: "VivianAgent", clearance: project.compat ? "兼容模式" : "本地工作区",
  date: "", lead: "", abstract: "", findings: [], source: "",
})) : content.records;

export function columnFiles(lane: number) {
  return records
    .map((record, index) => ({ record, index }))
    .filter(({ record }) => record.category === archiveColumns[lane])
    .map(({ index }) => index);
}
export function fileLocation(index: number) {
  const lane = archiveColumns.indexOf(records[index].category);
  const row = 12 + columnFiles(lane).indexOf(index);
  return { lane, row, slot: lane * 32 + row };
}
export function fileAtSlot(slot: number) {
  const files = columnFiles(Math.floor(slot / 32));
  return files[Math.max(0, Math.min(files.length - 1, (slot % 32) - 12))];
}
