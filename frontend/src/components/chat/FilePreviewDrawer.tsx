import { DownloadOutlined } from '@ant-design/icons';
import { Alert, Button, Drawer, Empty, Image, Spin, Tooltip, Typography, message } from 'antd';
import { useEffect, useState } from 'react';
import { download, fetchBlob } from '../../api/client';
import type { PreviewFile } from '../../utils/files';
import Markdown from './Markdown';

// 类型定义在 utils/files.ts（正文文件链接也要用），这里保留原导出位置。
export type { PreviewFile };

// SVG 经 blob URL 放进 <img> 渲染，脚本不会执行，与普通图片同样安全。
const IMAGE_EXTS = ['.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg'];
const TEXT_EXTS = ['.txt', '.log', '.csv'];
// 扩展名 → highlight.js 语言名；未列出的扩展名不做代码高亮。
const CODE_LANGS: Record<string, string> = {
  '.py': 'python',
  '.js': 'javascript',
  '.jsx': 'jsx',
  '.ts': 'typescript',
  '.tsx': 'tsx',
  '.json': 'json',
  '.yaml': 'yaml',
  '.yml': 'yaml',
  '.xml': 'xml',
  '.html': 'xml',
  '.css': 'css',
  '.sh': 'bash',
  '.sql': 'sql',
  '.toml': 'ini',
  '.ini': 'ini',
  '.conf': 'ini',
  '.c': 'c',
  '.h': 'c',
  '.cpp': 'cpp',
  '.java': 'java',
  '.go': 'go',
  '.rs': 'rust',
  '.rb': 'ruby',
  '.php': 'php',
};

// 文本类超过该大小不在线渲染，避免超大文件卡住页面。
const MAX_TEXT_SIZE = 2 * 1024 * 1024;

type Kind = 'image' | 'pdf' | 'markdown' | 'code' | 'text' | 'unsupported';

function extOf(name: string): string {
  const i = name.lastIndexOf('.');
  return i >= 0 ? name.slice(i).toLowerCase() : '';
}

function kindOf(name: string): Kind {
  const ext = extOf(name);
  if (IMAGE_EXTS.includes(ext)) return 'image';
  if (ext === '.pdf') return 'pdf';
  if (ext === '.md' || ext === '.markdown') return 'markdown';
  if (CODE_LANGS[ext]) return 'code';
  if (TEXT_EXTS.includes(ext)) return 'text';
  // 无扩展名（Dockerfile、LICENSE）与点文件（.env、.gitignore）多为纯文本；
  // 二进制内容由加载后的空字节检测兜底。
  if (ext === '' || ext === name.toLowerCase()) return 'text';
  return 'unsupported';
}

interface PreviewContent {
  url?: string;
  text?: string;
  tooLarge?: boolean;
  binary?: boolean;
}

export default function FilePreviewDrawer({
  file,
  onClose,
}: {
  file: PreviewFile | null;
  onClose: () => void;
}) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [content, setContent] = useState<PreviewContent>({});

  const kind = file ? kindOf(file.name) : 'unsupported';
  // 虚拟路径与文件面板、正文文件链接一致：/workspace/... 或 /uploads/...
  const virtualPath = file ? `/${file.root}/${file.path}` : '';

  useEffect(() => {
    if (!file || kind === 'unsupported') return;
    let cancelled = false;
    let objectUrl: string | null = null;
    setLoading(true);
    setError(null);
    setContent({});
    (async () => {
      const blob = await fetchBlob(
        `/files/download?root=${file.root}&path=${encodeURIComponent(file.path)}`,
      );
      if (cancelled) return;
      if (kind === 'image' || kind === 'pdf') {
        // PDF 强制 MIME，避免后端按扩展名猜错导致 iframe 触发下载。
        const typed =
          kind === 'pdf' ? new Blob([blob], { type: 'application/pdf' }) : blob;
        objectUrl = URL.createObjectURL(typed);
        setContent({ url: objectUrl });
      } else {
        if (blob.size > MAX_TEXT_SIZE) {
          setContent({ tooLarge: true });
        } else {
          const text = await blob.text();
          if (cancelled) return;
          // 含空字节说明是二进制，不能当文本渲染。
          setContent(text.includes('\0') ? { binary: true } : { text });
        }
      }
    })()
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : '加载失败');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [file, kind]);

  const handleDownload = () => {
    if (!file) return;
    void download(
      `/files/download?root=${file.root}&path=${encodeURIComponent(file.path)}`,
      file.name,
    ).catch((err) => message.error(err instanceof Error ? err.message : '下载失败'));
  };

  const renderBody = () => {
    if (!file) return null;
    if (loading) {
      return (
        <div className="file-preview-status">
          <Spin />
        </div>
      );
    }
    if (error) {
      return <Alert type="error" showIcon message="预览加载失败" description={error} />;
    }
    if (kind === 'unsupported' || content.tooLarge || content.binary) {
      return (
        <div className="file-preview-status">
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={
              content.tooLarge
                ? '文件超过 2MB，暂不支持在线预览，请下载查看'
                : '该文件类型暂不支持在线预览，请下载查看'
            }
          >
            <Button icon={<DownloadOutlined />} onClick={handleDownload}>
              下载文件
            </Button>
          </Empty>
        </div>
      );
    }
    if (kind === 'image' && content.url) {
      return (
        <div className="file-preview-image">
          <Image src={content.url} alt={file.name} style={{ maxWidth: '100%' }} />
        </div>
      );
    }
    if (kind === 'pdf' && content.url) {
      return <iframe className="file-preview-pdf" src={content.url} title={file.name} />;
    }
    if (content.text === undefined) return null;
    if (kind === 'markdown') return <Markdown text={content.text} />;
    if (kind === 'code') {
      // 复用消息里的 Markdown 渲染链路做代码高亮；四反引号围栏
      // 保证文件内容里的普通 ``` 不会提前闭合代码块。
      const lang = CODE_LANGS[extOf(file.name)];
      return <Markdown text={`\`\`\`\`${lang}\n${content.text}\n\`\`\`\``} />;
    }
    return <pre className="file-preview-text">{content.text}</pre>;
  };

  return (
    <Drawer
      rootClassName="file-preview-drawer"
      placement="right"
      width="min(760px, 94vw)"
      open={!!file}
      onClose={onClose}
      destroyOnClose
      title={
        file && (
          <div className="file-preview-heading">
            <Tooltip title={file.name} mouseEnterDelay={0.5}>
              <span className="file-preview-title">{file.name}</span>
            </Tooltip>
            <Typography.Text
              className="file-preview-path"
              type="secondary"
              copyable={{ text: virtualPath }}
              ellipsis={{ tooltip: virtualPath }}
            >
              {virtualPath}
            </Typography.Text>
          </div>
        )
      }
      extra={
        <Tooltip title="下载">
          <Button type="text" icon={<DownloadOutlined />} onClick={handleDownload} />
        </Tooltip>
      }
    >
      {renderBody()}
    </Drawer>
  );
}