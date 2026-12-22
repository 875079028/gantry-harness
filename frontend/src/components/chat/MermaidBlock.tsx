import {
  CodeOutlined,
  CopyOutlined,
  FullscreenOutlined,
  PartitionOutlined,
} from '@ant-design/icons';
import { Modal, Spin, Tooltip, message } from 'antd';
import copy from 'copy-to-clipboard';
import { memo, useEffect, useId, useState } from 'react';

// mermaid is ~1MB gzipped; load it as a separate chunk only when a
// mermaid code block actually appears, keeping it out of the main bundle.
let mermaidLoader: Promise<typeof import('mermaid').default> | null = null;
function loadMermaid() {
  if (!mermaidLoader) {
    mermaidLoader = import('mermaid').then((m) => {
      m.default.initialize({ startOnLoad: false, securityLevel: 'strict', theme: 'neutral' });
      return m.default;
    });
    // Allow retry on next block if the chunk itself fails to load.
    mermaidLoader.catch(() => {
      mermaidLoader = null;
    });
  }
  return mermaidLoader;
}

/** Renders a ```mermaid block as SVG. While the answer is still streaming
 * (live) or the syntax is invalid, falls back to showing the source code. */
function MermaidBlock({ code, live }: { code: string; live: boolean }) {
  const [svg, setSvg] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [showCode, setShowCode] = useState(false);
  const [fullOpen, setFullOpen] = useState(false);
  // useId guarantees a unique DOM id even with multiple diagrams on screen.
  const id = `mermaid${useId().replace(/[^a-zA-Z0-9]/g, '')}`;

  useEffect(() => {
    if (live) return;
    let cancelled = false;
    setSvg(null);
    setFailed(false);
    loadMermaid()
      .then(async (mermaid) => {
        const valid = await mermaid.parse(code, { suppressErrors: true });
        if (!valid) {
          if (!cancelled) setFailed(true);
          return;
        }
        const { svg } = await mermaid.render(id, code);
        if (!cancelled) setSvg(svg);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [code, live, id]);

  if (live || failed) {
    return (
      <>
        {failed && (
          <div className="md-mermaid-failed-tip">
            图表语法解析失败（如参与者名用了 loop/alt 等保留字），已显示源码
          </div>
        )}
        <pre>
          <code>{code}</code>
        </pre>
      </>
    );
  }
  if (svg === null) {
    return (
      <div className="md-mermaid-loading">
        <Spin size="small" /> 图表渲染中…
      </div>
    );
  }
  // securityLevel 'strict' makes mermaid sanitize labels before output.
  const diagram = (cls: string) => (
    <div className={cls} dangerouslySetInnerHTML={{ __html: svg }} />
  );
  return (
    <div className="md-mermaid-wrap">
      <span className="md-mermaid-toolbar">
        {/* zIndex below the Modal mask so tooltips never linger above it. */}
        <Tooltip title={showCode ? '显示图表' : '查看源码'} zIndex={900}>
          {showCode ? (
            <PartitionOutlined onClick={() => setShowCode(false)} />
          ) : (
            <CodeOutlined onClick={() => setShowCode(true)} />
          )}
        </Tooltip>
        <Tooltip title="复制源码" zIndex={900}>
          <CopyOutlined
            onClick={() =>
              copy(code)
                ? message.success('已复制图表源码')
                : message.error('复制失败，请手动选择复制')
            }
          />
        </Tooltip>
        <Tooltip title="全屏查看" zIndex={900}>
          <FullscreenOutlined onClick={() => setFullOpen(true)} />
        </Tooltip>
      </span>
      {showCode ? (
        <pre>
          <code>{code}</code>
        </pre>
      ) : (
        diagram('md-mermaid')
      )}
      <Modal
        title="流程图"
        open={fullOpen}
        onCancel={() => setFullOpen(false)}
        footer={null}
        width="90vw"
        centered
      >
        {diagram('md-mermaid-full')}
      </Modal>
    </div>
  );
}

export default memo(MermaidBlock);