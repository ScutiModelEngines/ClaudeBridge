import type { SessionRow, Transport, WorkflowChange, WorkflowTask, WorkflowTaskFields } from "./types";
import { rows } from "./fake-data";
import { nextDemoId, cancelTurn, emit, status } from "./fake-events";

const workflows = new Map<string, WorkflowTask[]>();

function taskFrom(fields: WorkflowTaskFields, parent: SessionRow): WorkflowTask {
  return {...fields, depends_on: fields.depends_on ?? [], id: "task-" + nextDemoId(), cwd: parent.cwd, status: "pending", session_id: null};
}

export function demoWorkflow(sessions: Pick<Transport, "createSession" | "patchSession" | "sendMessage">) {
  return {
    async getWorkflow(id: string): Promise<WorkflowTask[]> {
      return structuredClone(workflows.get(id) ?? []);
    },
    async changeWorkflow(id: string, change: WorkflowChange): Promise<WorkflowTask[]> {
      const parent = rows[id];
      if (!parent) throw new Error("Session not found.");
      const tasks = workflows.get(id) ?? [];
      if (change.action === "add") {
        const {action, ...fields} = change;
        tasks.push(taskFrom(fields, parent));
      } else if (change.action === "import") {
        const ids = new Map(tasks.map(task => [task.title, task.id]));
        const imported = change.plan.map(fields => {
          const depends_on = (fields.depends_on ?? []).map(title => {
            const dependency = ids.get(title);
            if (!dependency) throw new Error("Unknown prerequisite: " + title);
            return dependency;
          });
          const task = taskFrom({...fields, depends_on}, parent);
          ids.set(task.title, task.id);
          return task;
        });
        tasks.push(...imported);
      } else {
        const task = tasks.find(item => item.id === change.task_id);
        if (!task) throw new Error("Task not found.");
        if (change.action === "start") {
          if (task.status !== "pending" || !task.depends_on.every(dep => tasks.some(item => item.id === dep && item.status === "completed"))) {
            throw new Error("Task prerequisites are incomplete or task is already started.");
          }
          task.status = "starting";
          workflows.set(id, tasks);
          try {
            const child = await sessions.createSession({cwd: parent.cwd, provider: task.provider || parent.provider,
              model: task.model, effort: task.effort || parent.effort, permission_mode: "bypassPermissions"});
            task.session_id = child.id;
            await sessions.patchSession(child.id, {title: task.title});
            await sessions.sendMessage(child.id, task.prompt);
            task.status = "running";
          } catch (error) {
            task.status = "interrupted";
            throw error;
          }
        } else if (change.action === "stop" || change.action === "reset") {
          if (task.session_id) {
            cancelTurn(task.session_id);
            emit(task.session_id, status("stopped"));
          }
          if (change.action === "reset") {
            task.status = "pending";
            task.session_id = null;
            delete task.result;
            delete task.review;
            delete task.workspace_changes;
          }
        } else if (change.action === "complete") {
          const state = task.session_id && rows[task.session_id]?.state;
          if (state && !["idle", "stopped", "error"].includes(state)) throw new Error("Wait for the task session to finish.");
          task.status = "completed";
          task.review = change.review ?? "";
          task.result = {confirmed_edits: [], outside_ownership: [], scope: "Demo data", outcome: "completed"};
        }
      }
      workflows.set(id, tasks);
      return structuredClone(tasks);
    },
  };
}
