export type Role = "admin" | "academic_head" | "dept_head" | "mentor" | "faculty" | "student" | "sales_head" | "operations";

export interface User {
  id: number;
  name: string;
  email: string;
  role: Role;
  base_role?: Role; // set when a faculty member also mentors a batch (role is then "mentor")
  batch_id?: number | null;
  batch_name?: string | null;
  department_id?: number | null;
  must_change_password?: boolean;
}

export interface Batch {
  id: number;
  name: string;
  mode: "online" | "offline";
  department_id: number;
  class_days?: string | null;
  timing?: "morning" | "afternoon" | "full_day" | null;
  mentor_id?: number | null;
  mentor_name?: string | null;
  students?: number;
}

export interface Department {
  id: number;
  name: string;
  code: string;
  modes?: string | null;
  subjects?: string[]; // the department's subjects; new batches start with them
}

export interface StaffLite {
  id: number;
  name: string;
  role: Role;
}

export interface FacultyBatch {
  batch_id: number;
  faculty_id: number;
  faculty_name: string;
  subject: string;
}

export interface BatchModule {
  batch_id: number;
  subject: string;
  n: number;
  faculty: { id: number; name: string }[];
  mine: boolean;
}

/** the modules of a batch someone can give tasks for: all of them for the mentor / heads, else only their own */
export const taskModules = (meta: Meta, bid: unknown) => {
  const all = (meta.batch_modules || []).filter((m) => String(m.batch_id) === String(bid));
  return (meta.module_scope || {})[String(bid)] === "all" ? all : all.filter((m) => m.mine);
};

export interface Settings {
  institute_name?: string;
  min_closed_tasks: number;
  min_completion: number;
  [k: string]: any;
}

export interface Meta {
  batches: Batch[];
  departments: Department[];
  staff: StaffLite[];
  faculty_batches: FacultyBatch[];
  batch_subjects: { batch_id: number; subject: string }[];
  /** each batch's modules in its own order, with their (active) faculty; mine = this person teaches it */
  batch_modules: BatchModule[];
  /** per batch: "all" (mentor / heads see and task every module) or "own" (only the modules they teach) */
  module_scope: Record<string, "all" | "own">;
  settings: Settings;
  report_kinds?: string[];
  ai_enabled?: boolean;
}

export interface PublicConfig {
  demo?: boolean;
  password_reset?: boolean;
  institute_name?: string;
}

export const STAFF_ROLES: Role[] = ["admin", "academic_head", "dept_head", "mentor", "faculty"];
export const isStaffRole = (r?: Role) => !!r && STAFF_ROLES.includes(r);
export const isHeadRole = (r?: Role) => r === "admin" || r === "academic_head";
// the sales head works only with leads (Refer & Earn); heads see leads too, under Manage → Referrals
export const isSalesRole = (r?: Role) => r === "sales_head";
// Department of Operations: sees every department, changes nothing
export const isOpsRole = (r?: Role) => r === "operations";
export const canAskRole = (r?: Role) => !!r && ["admin", "academic_head", "dept_head", "mentor", "operations"].includes(r);
