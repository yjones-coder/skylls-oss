import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import SkillContent from '../components/SkillContent'

let container: HTMLDivElement
let root: Root

beforeEach(() => {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
})

afterEach(() => {
  act(() => { root.unmount() })
  container.remove()
})

describe('SkillContent preview image filtering', () => {
  it('renders no remote https or http img in preview', async () => {
    const md = [
      '![x](https://attacker.example/beacon.png?u=1)',
      '',
      '![r][1]',
      '',
      '[1]: http://203.0.113.9/p.gif',
    ].join('\n')

    await act(async () => {
      root.render(<SkillContent content={md} />)
    })

    const srcs = Array.from(container.querySelectorAll('img')).map((img) => img.getAttribute('src'))
    expect(srcs).not.toContain('https://attacker.example/beacon.png?u=1')
    expect(srcs).not.toContain('http://203.0.113.9/p.gif')
    expect(container.textContent).toContain('[image: x]')
    expect(container.textContent).toContain('[image: r]')
  })

  it('still renders a relative image and a data image in preview', async () => {
    const dataUrl = 'data:image/gif;base64,R0lGODlhAQABAAAAACwAAAAAAQABAAAC'
    const md = `![ok](./local.png)\n\n![d](${dataUrl})`

    await act(async () => {
      root.render(<SkillContent content={md} />)
    })

    const srcs = Array.from(container.querySelectorAll('img')).map((img) => img.getAttribute('src'))
    expect(srcs).toContain('./local.png')
    expect(srcs).toContain(dataUrl)
  })

  it('drops a protocol-relative image', async () => {
    await act(async () => {
      root.render(<SkillContent content="![z](//evil.example/x.png)" />)
    })

    expect(container.querySelectorAll('img')).toHaveLength(0)
    expect(container.textContent).toContain('[image: z]')
  })
})
