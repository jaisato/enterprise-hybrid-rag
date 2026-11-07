export type Role = "viewer" | "editor" | "admin";
export const roleLabel: Record<Role, string> = {
    viewer: "Lector",
    editor: "Editor",
    admin: "Administrador",
};
export interface Membership {
    tenant_id: string;
    tenant_name: string;
    role: Role;
}
export interface Identity {
    user_id: string;
    display_name: string;
    memberships: Membership[];
}
export interface Document {
    id: string;
    title: string;
    required_role: Role;
    active_version: number | null;
    created_at: string;
}
