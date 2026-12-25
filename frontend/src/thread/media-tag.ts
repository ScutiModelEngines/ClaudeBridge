export function mediaTag(file: string): "img" | "audio" | "video" | null {
  return /\.(png|jpe?g|webp|gif|svg)$/i.test(file) ? "img"
    : /\.(wav|mp3|ogg|flac|m4a|aac)$/i.test(file) ? "audio"
      : /\.(mp4|webm)$/i.test(file) ? "video" : null
}
