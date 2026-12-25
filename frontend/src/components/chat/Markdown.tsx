import 'katex/dist/katex.min.css';
import { memo, useMemo } from 'react';
import ReactMarkdown, { type Components } from 'react-markdown';
import rehypeHighlight from 'rehype-highlight';
import rehypeKatex from 'rehype-katex';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import type { Link, Root, Text } from 'mdast';
import type { Node, Parent } from 'unist';
import type { PluggableList, Plugin } from 'unified';
import { resolveVirtualPath } from '../../utils/files';
import { FileLink } from './FileLink';
import MermaidBlock from './MermaidBlock';

// 模型有时不用 Markdown 链接语法而是直接写带虚拟根的路径（/workspace/x.png、
// uploads/a.svg）：在 mdast 文本节点上按正则切成 text + link，让它和 [x](path)
// 走同一条渲染链路。只认带虚拟根的显式路径——裸文件名没有目录信息，
// 不在这里猜（工具产出的文件由 tool block 的 files 字段结构化给出）。
// 前面必须是行首或分隔符，避免命中 URL 中段。
const BARE_PATH_RE =
  /(^|[\s(（\[【"'“‘：:>,，、;；])(\/?(?:workspace|uploads)\/[^\s<>"'`()（）\[\]【】,，。；、！？!?:：]+)/g;
// 只有末段带扩展名的才算文件，目录提及（如 /workspace/output/）不转链接。
const FILE_LIKE_RE = /\/[^/]+\.[A-Za-z0-9]{1,8}$/;

function textNode(value: string): Text {
  return { type: 'text', value };
}

function linkNode(url: string): Link {
  return { type: 'link', url, title: null, children: [textNode(url)] };
}

function splitBarePaths(value: string): Node[] | null {
  const parts: Node[] = [];
  let last = 0;
  for (const m of value.matchAll(BARE_PATH_RE)) {
    const lead = m[1];
    // 句末标点不属于路径：见 /workspace/a.png。 → a.png
    const path = m[2].replace(/[.,;:!?。，；：！？]+$/, '');
    if (!FILE_LIKE_RE.test(path)) continue;
    const before = value.slice(last, m.index) + lead;
    if (before) parts.push(textNode(before));
    parts.push(linkNode(path));
    last = m.index + m[0].length - (m[2].length - path.length);
  }
  if (parts.length === 0) return null;
  if (last < value.length) parts.push(textNode(value.slice(last)));
  return parts;
}

function linkify(node: Node): void {
  // link 里的 url 已是链接；code / inlineCode 没有 text 子节点，自然跳过。
  if (node.type === 'link' || node.type === 'linkReference') return;
  if (!('children' in node) || !Array.isArray(node.children)) return;
  const next: Node[] = [];
  let changed = false;
  for (const child of node.children as Node[]) {
    if (child.type === 'text' && 'value' in child && typeof child.value === 'string') {
      const parts = splitBarePaths(child.value);
      if (parts) {
        changed = true;
        next.push(...parts);
        continue;
      }
    }
    linkify(child);
    next.push(child);
  }
  if (changed) (node as Parent).children = next;
}

const remarkFileLinks: Plugin<[], Root> = () => (tree) => {
  linkify(tree);
};

const REMARK_PLUGINS: PluggableList = [remarkGfm, remarkMath, remarkFileLinks];
// throwOnError:false keeps malformed formulas visible as source instead of
// crashing the whole message render.
const REHYPE_PLUGINS: PluggableList = [
  rehypeHighlight,
  [rehypeKatex, { throwOnError: false, strict: 'ignore' }],
];

// Markdown parsing + syntax highlight is the heaviest render cost in the
// chat list; memo keeps untouched history blocks from re-parsing on every delta.
function Markdown({ text, live = false }: { text: string; live?: boolean }) {
  const components = useMemo<Components>(
    () => ({
      // react-markdown 会把 hast node 一并传进来，解构掉避免 leak 到 DOM 属性。
      code({ node: _node, className, children, ...props }) {
        if (className?.split(' ').includes('language-mermaid')) {
          return <MermaidBlock code={String(children).replace(/\n$/, '')} live={live} />;
        }
        return (
          <code className={className} {...props}>
            {children}
          </code>
        );
      },
      a({ href, children }) {
        const file = resolveVirtualPath(href);
        if (file) return <FileLink file={file} label={children} />;
        // 外链新标签打开；站内锚点等保持默认行为。
        if (/^https?:\/\//i.test(href ?? '')) {
          return (
            <a href={href} target="_blank" rel="noopener noreferrer">
              {children}
            </a>
          );
        }
        return <a href={href}>{children}</a>;
      },
      img({ src, alt }) {
        // 模型用图片语法引用生成的文件时不内联加载（<img> 带不了鉴权头，
        // 虚拟路径也不是可访问的 URL），与链接一样渲染成可点击的文件项。
        const file = resolveVirtualPath(src);
        if (file) return <FileLink file={file} label={alt?.trim() || undefined} />;
        return <img src={src} alt={alt} />;
      },
    }),
    [live],
  );
  return (
    <div className="md-body">
      <ReactMarkdown
        remarkPlugins={REMARK_PLUGINS}
        rehypePlugins={REHYPE_PLUGINS}
        components={components}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}

export default memo(Markdown);