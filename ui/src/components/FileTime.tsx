import { useId } from 'react'

export default function FileTime({ file_mtime, tested_date }: { file_mtime?: string | null; tested_date?: string | null }) {
  const descriptionId = useId()
  const time = file_mtime ? new Date(file_mtime) : null
  const available = time && !Number.isNaN(time.getTime())
  return <span className="file-time">
    {available ? <>
      <time dateTime={time.toISOString()} aria-describedby={descriptionId}>{time.toLocaleString()}</time>
      <span id={descriptionId} className="sr-only">{time.toISOString()}</span>
    </> : <span>time unavailable</span>}
    {tested_date != null && <span className="tested-date"> · tested_date: {tested_date}</span>}
  </span>
}
