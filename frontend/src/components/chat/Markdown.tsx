import 'katex/dist/katex.min.css';
import { memo, useMemo } from 'react';
import ReactMarkdown, { type Components } from 'react-markdown';
import rehypeHighlight from 'rehype-highlight';
import rehypeKatex from 'rehype-katex';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import type { PluggableList } from 'unified';
import MermaidBlock from './MermaidBlock';

const REMARK_PLUGINS: PluggableList = [remarkGfm, remarkMath];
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
      code({ className, children, ...props }) {
        if (className?.split(' ').includes('language-mermaid')) {
          return <MermaidBlock code={String(children).replace(/\n$/, '')} live={live} />;
        }
        return (
          <code className={className} {...props}>
            {children}
          </code>
        );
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