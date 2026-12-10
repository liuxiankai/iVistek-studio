import DOMPurify from 'dompurify'
import MarkdownIt from 'markdown-it'
import { derive, view } from '../../lib/viewModel'
type Props = { text: string } & {}
export default view<Props>((props) => {
  const markdown = new MarkdownIt({ html: false, linkify: true, breaks: true })
  markdown.renderer.rules.image = (tokens, index) =>
    markdown.utils.escapeHtml(tokens[index]?.content || '图片')
  markdown.renderer.rules.link_open = (tokens, index, options, _env, self) => {
    tokens[index]?.attrSet('target', '_blank')
    tokens[index]?.attrSet('rel', 'noopener noreferrer')
    return self.renderToken(tokens, index, options)
  }
  const rendered = derive(() =>
    DOMPurify.sanitize(markdown.render(props.text), {
      ALLOWED_TAGS: [
        'p',
        'br',
        'strong',
        'em',
        's',
        'h1',
        'h2',
        'h3',
        'h4',
        'h5',
        'h6',
        'ul',
        'ol',
        'li',
        'blockquote',
        'pre',
        'code',
        'hr',
        'table',
        'thead',
        'tbody',
        'tr',
        'th',
        'td',
        'a',
      ],
      ALLOWED_ATTR: ['href', 'title', 'target', 'rel', 'start'],
    }),
  )
  const bindings = { rendered }
  return () => {
    const rendered = bindings.rendered.value

    return (
      <>
        <div dangerouslySetInnerHTML={{ __html: rendered }} />
      </>
    )
  }
})
