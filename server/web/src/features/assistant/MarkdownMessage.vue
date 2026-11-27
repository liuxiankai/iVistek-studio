<script setup lang="ts">
import { computed } from 'vue'
import MarkdownIt from 'markdown-it'
import DOMPurify from 'dompurify'

const props = defineProps<{ text: string }>()
const markdown = new MarkdownIt({ html: false, linkify: true, breaks: true })
// Model output must never trigger remote image requests or embed executable markup.
markdown.renderer.rules.image = (tokens, index) =>
  markdown.utils.escapeHtml(tokens[index]?.content || '图片')
markdown.renderer.rules.link_open = (tokens, index, options, _env, self) => {
  tokens[index]?.attrSet('target', '_blank')
  tokens[index]?.attrSet('rel', 'noopener noreferrer')
  return self.renderToken(tokens, index, options)
}
const rendered = computed(() =>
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
</script>
<template>
  <!-- Rendering is escaped by MarkdownIt, then restricted to text formatting by DOMPurify. -->
  <!-- eslint-disable-next-line vue/no-v-html -->
  <div class="assistant-markdown" v-html="rendered" />
</template>
<style scoped>
.assistant-markdown {
  line-height: 1.85;
  overflow-wrap: anywhere;
  min-width: 0;
  font-size: 14px;
}
.assistant-markdown :deep(> :first-child) {
  margin-top: 0;
}
.assistant-markdown :deep(> :last-child) {
  margin-bottom: 0;
}
.assistant-markdown :deep(p) {
  margin: 10px 0;
  line-height: inherit;
}
.assistant-markdown :deep(h1),
.assistant-markdown :deep(h2),
.assistant-markdown :deep(h3) {
  margin: 24px 0 10px;
  line-height: 1.5;
  letter-spacing: normal;
}
.assistant-markdown :deep(h1) {
  font-size: 21px;
}
.assistant-markdown :deep(h2) {
  font-size: 18px;
}
.assistant-markdown :deep(h3) {
  font-size: 15px;
}
.assistant-markdown :deep(ul),
.assistant-markdown :deep(ol) {
  padding-left: 24px;
  margin: 10px 0;
}
.assistant-markdown :deep(li) {
  margin: 5px 0;
}
.assistant-markdown :deep(li > p) {
  margin: 4px 0;
}
.assistant-markdown :deep(code) {
  font-family: Consolas, monospace;
  font-size: 0.9em;
  background: var(--canvas);
  border-radius: 4px;
  padding: 2px 5px;
}
.assistant-markdown :deep(pre) {
  background: var(--canvas);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px;
  overflow-x: auto;
  max-width: 100%;
}
.assistant-markdown :deep(pre code) {
  padding: 0;
  background: transparent;
  white-space: pre;
  overflow-wrap: normal;
}
.assistant-markdown :deep(blockquote) {
  margin: 16px 0;
  border-left: 3px solid var(--accent);
  padding: 4px 16px;
  color: var(--muted);
  background: var(--canvas);
}
.assistant-markdown :deep(table) {
  display: block;
  max-width: 100%;
  overflow-x: auto;
  border-collapse: collapse;
  margin: 16px 0;
  font-size: 13px;
}
.assistant-markdown :deep(th),
.assistant-markdown :deep(td) {
  text-align: left;
  border: 1px solid var(--border);
  padding: 9px 14px;
  min-width: 100px;
}
.assistant-markdown :deep(th) {
  background: var(--canvas);
  font-weight: 600;
}
.assistant-markdown :deep(a) {
  color: var(--accent);
  text-decoration: underline;
  text-underline-offset: 3px;
}
.assistant-markdown :deep(hr) {
  border: 0;
  border-top: 1px solid var(--border);
  margin: 22px 0;
}
</style>
