export const tableActions = [
  ["row-above", "Insert row above"], ["row-below", "Insert row below"],
  ["column-left", "Insert column left"], ["column-right", "Insert column right"],
  ["delete-row", "Delete row"], ["delete-column", "Delete column"], ["delete-table", "Delete table"],
] as const
export type TableAction = typeof tableActions[number][0]
