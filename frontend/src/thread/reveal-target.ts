import { nextTick } from "vue";

const HIT_CLASS = "thread-hit";
const HIT_MS = 1400;

function nextFrame(): Promise<void> {
  return new Promise((resolve) => {
    if (typeof requestAnimationFrame === "function") requestAnimationFrame(() => resolve());
    else setTimeout(resolve, 0);
  });
}

function openAncestors(target: HTMLElement): void {
  for (let node: HTMLElement | null = target; node; node = node.parentElement) {
    if (node.matches(".turn-work")) (node as HTMLDetailsElement).open = true;
    else if (node.matches("details:not([open])")) node.querySelector<HTMLElement>(":scope > summary")?.click();
    if (node.matches(".turn-steps > [hidden]")) node.closest(".turn-work")?.querySelector<HTMLElement>(".turn-earlier")?.click();
  }
}

/** Opens whatever hides the target (folded steps, earlier items), brings it to the middle and flashes it. */
export async function revealTarget(history: HTMLElement | undefined, target: HTMLElement | null): Promise<boolean> {
  if (!history || !target || !history.contains(target)) return false;
  openAncestors(target);
  await nextTick();
  await nextFrame();
  target.scrollIntoView({ block: "center" });
  target.classList.remove(HIT_CLASS);
  void target.offsetWidth;
  target.classList.add(HIT_CLASS);
  setTimeout(() => target.classList.remove(HIT_CLASS), HIT_MS);
  return true;
}

export function findMessage(history: HTMLElement | undefined, messageId: string): HTMLElement | null {
  if (!history) return null;
  for (const node of history.querySelectorAll<HTMLElement>("[data-message-id]")) {
    if (node.dataset.messageId === messageId) return node;
  }
  return null;
}

export function findCard(history: HTMLElement | undefined, turnKey: string, cardKey: string): HTMLElement | null {
  if (!history) return null;
  const turn = [...history.querySelectorAll<HTMLElement>("[data-turn-key]")]
    .find((node) => node.dataset.turnKey === turnKey);
  if (!turn) return null;
  for (const card of turn.querySelectorAll<HTMLElement>("[data-card-key]")) {
    if (card.dataset.cardKey === cardKey) return card;
  }
  return null;
}
