import type {Attachment} from "../api/types"

const limits = {count: 5, image: 5_000_000, text: 200_000}
const imageTypes = ["image/png", "image/jpeg", "image/gif", "image/webp"]

// Appends what fits to the list and returns the names of the rest.
export async function addAttachments(list: Attachment[], files: File[]): Promise<string[]> {
  const skipped: string[] = []
  for (const file of files) {
    if (list.length >= limits.count) { skipped.push(file.name); continue }
    try {
      if (imageTypes.includes(file.type) && file.size <= limits.image) {
        const bytes = new Uint8Array(await file.arrayBuffer())
        let binary = ""
        for (let i = 0; i < bytes.length; i += 32768) binary += String.fromCharCode(...bytes.subarray(i, i + 32768))
        list.push({name: file.name || "picture", type: file.type, data: btoa(binary)})
      } else if (!file.type.startsWith("image/") && file.size <= limits.text) {
        const body = await file.text()
        if (body.includes("\0")) throw new Error("binary")
        list.push({name: file.name, text: body})
      } else skipped.push(file.name)
    } catch { skipped.push(file.name) }
  }
  return skipped
}
