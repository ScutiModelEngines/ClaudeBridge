import type { ProjectProfile, ProjectProfileFields } from "./types";

/** Demo profile state: one saved profile for the demo folder, nothing for any other. */
export const profile: ProjectProfile = {
  host: "local",
  folder: "D:\\Work\\ClaudeBridge",
  saved: true,
  providers: ["freemodels", "codex", "claude", "deepseek", "minimax", "openai", "anthropic", "openrouter"],
  fixed_names: ["search", "tts", "stt", "image", "video", "rerank", "decision", "embeddings", "roblox-studio"],
  enabled_names: ["search"],
  provider: "codex",
  model: "sonnet",
  effort: "medium",
  auto: false,
  mcps: ["search"],
  auto_compact: 85,
  availability: {
    models: ["haiku", "sonnet", "opus", "fable"],
    model_ok: true,
    model_problem: null,
    mcp_stale: [],
    mcp_disabled: [],
    unavailable: false,
  },
};

/** Empty row: what a project without a profile shows in the form. */
export const emptyProfile = (host: string, folder: string): ProjectProfile => ({
  host, folder, saved: false,
  providers: profile.providers,
  fixed_names: profile.fixed_names,
  enabled_names: profile.enabled_names,
  provider: null,
  model: null,
  effort: null,
  auto: null,
  mcps: null,
  auto_compact: null,
  availability: null,
});

export const fakeProfile = {
  async readProjectProfile(cwd: string): Promise<ProjectProfile> {
    await new Promise((resolve) => setTimeout(resolve, 200));
    return cwd === "D:\\Work\\ClaudeBridge" ? { ...profile } : emptyProfile("local", cwd);
  },
  async saveProjectProfile(fields: ProjectProfileFields): Promise<ProjectProfile> {
    await new Promise((resolve) => setTimeout(resolve, 200));
    return { ...profile, ...fields, saved: true } as ProjectProfile;
  },
  async resetProjectProfile(fields: {host: string; folder: string}): Promise<ProjectProfile> {
    await new Promise((resolve) => setTimeout(resolve, 200));
    return emptyProfile(fields.host, fields.folder);
  },
};
