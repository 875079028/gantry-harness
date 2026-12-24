import {
  CopyOutlined,
  DeleteOutlined,
  DownloadOutlined,
  FileImageOutlined,
  FileOutlined,
  FileTextOutlined,
  FolderFilled,
  FolderOpenFilled,
  ReloadOutlined,
} from '@ant-design/icons';
import { Button, Empty, Popconfirm, Tooltip, Tree, message } from 'antd';
import type { DataNode } from 'antd/es/tree';
import copy from 'copy-to-clipboard';
import { useCallback, useEffect, useState, type Key } from 'react';
import { api, download } from '../../api/client';
import { formatBytes } from '../../utils/format';
import type { PreviewFile } from './FilePreviewDrawer';

interface FileEntry {
  name: string;
  path: string;
  is_dir: boolean;
  size: number;
  modified: string;
}

interface FileNode extends DataNode {
  root: string;
  path: string;
  isDir: boolean;
  virtualPath: string;
  size?: number;
}

const ROOTS = [
  { root: 'workspace', label: '工作区', virtual: '/workspace' },
  { root: 'uploads', label: '上传文件', virtual: '/uploads' },
];

const ROOT_KEYS = ROOTS.map((r) => `${r.root}:`);

const IMAGE_EXTS = ['.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg'];
const DOC_EXTS = ['.pdf', '.txt', '.md', '.docx'];

function fileIcon(name: string) {
  const ext = name.slice(name.lastIndexOf('.')).toLowerCase();
  if (IMAGE_EXTS.includes(ext)) return <FileImageOutlined style={{ color: '#4f46e5' }} />;
  if (DOC_EXTS.includes(ext)) return <FileTextOutlined style={{ color: '#0891b2' }} />;
  return <FileOutlined style={{ color: '#9ca3af' }} />;
}

function copyText(text: string, label: string) {
  // navigator.clipboard is unavailable on plain-HTTP origins (e.g. the frp
  // tunnel); copy-to-clipboard falls back to execCommand there.
  if (copy(text)) {
    message.success(`已复制${label}`);
  } else {
    message.error('复制失败，请手动选择复制');
  }
}

function toNodes(root: string, virtualRoot: string, entries: FileEntry[]): FileNode[] {
  return entries.map((entry) => ({
    key: `${root}:${entry.path}`,
    root,
    path: entry.path,
    isDir: entry.is_dir,
    virtualPath: `${virtualRoot}/${entry.path}`,
    size: entry.size,
    isLeaf: !entry.is_dir,
    title: entry.name,
  }));
}

export default function FilePanel({
  onPreview,
}: {
  onPreview?: (file: PreviewFile) => void;
}) {
  const [treeData, setTreeData] = useState<FileNode[]>([]);
  const [treeKey, setTreeKey] = useState(0);
  const [empty, setEmpty] = useState(false);
  // Roots start expanded so the file list is visible without extra clicks.
  const [expandedKeys, setExpandedKeys] = useState<Key[]>(ROOT_KEYS);

  const initRoots = useCallback(async () => {
    const roots: FileNode[] = ROOTS.map((r) => ({
      key: `${r.root}:`,
      root: r.root,
      path: '',
      isDir: true,
      virtualPath: r.virtual,
      title: r.label,
    }));
    // Probe roots so empty spaces can show a hint right away.
    const results = await Promise.all(
      ROOTS.map((r) =>
        api<FileEntry[]>(`/files/entries?root=${r.root}`).catch(() => [] as FileEntry[]),
      ),
    );
    results.forEach((entries, i) => {
      const r = ROOTS[i];
      roots[i].children = toNodes(r.root, r.virtual, entries);
      if (entries.length === 0) roots[i].isLeaf = true;
    });
    setEmpty(results.every((entries) => entries.length === 0));
    setTreeData(roots);
    // Re-apply after data arrives: rc-tree drops unknown keys on first sync.
    setExpandedKeys([...ROOT_KEYS]);
  }, []);

  useEffect(() => {
    void initRoots();
  }, [initRoots, treeKey]);

  const onLoadData = useCallback(async (node: FileNode) => {
    const virtualRoot = ROOTS.find((r) => r.root === node.root)?.virtual ?? '';
    const entries = await api<FileEntry[]>(
      `/files/entries?root=${node.root}&path=${encodeURIComponent(node.path)}`,
    ).catch(() => [] as FileEntry[]);
    setTreeData((origin) =>
      origin.map((rootNode) => {
        if (rootNode.root !== node.root) return rootNode;
        const patch = (n: FileNode): FileNode => {
          if (n.key === node.key) {
            return {
              ...n,
              children: toNodes(node.root, virtualRoot, entries),
              isLeaf: entries.length === 0,
            };
          }
          if (n.children) return { ...n, children: n.children.map((c) => patch(c as FileNode)) };
          return n;
        };
        return patch(rootNode);
      }),
    );
  }, []);

  const removeEntry = useCallback(async (node: FileNode) => {
    try {
      await api(
        `/files/entry?root=${node.root}&path=${encodeURIComponent(node.path)}`,
        { method: 'DELETE' },
      );
      message.success(`已删除 ${node.title as string}`);
      setTreeKey((k) => k + 1);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '删除失败');
    }
  }, []);

  const titleRender = (node: DataNode) => {
    const n = node as FileNode;
    const isRoot = n.path === '';
    const icon = n.isDir ? (
      <FolderFilled style={{ color: '#f59e0b' }} />
    ) : (
      fileIcon(n.title as string)
    );
    const tip = n.isDir
      ? n.virtualPath
      : `${n.virtualPath} · ${formatBytes(n.size ?? 0)}${onPreview ? ' · 点击预览' : ''}`;
    const previewable = !n.isDir && !!onPreview;
    return (
      <span className="file-node">
        {icon}
        <Tooltip title={tip} mouseEnterDelay={0.5}>
          <span
            className={`file-node-name${isRoot ? ' root' : ''}${previewable ? ' previewable' : ''}`}
            onClick={
              previewable
                ? (e) => {
                    e.stopPropagation();
                    onPreview({ root: n.root, path: n.path, name: n.title as string });
                  }
                : undefined
            }
          >
            {n.title as string}
          </span>
        </Tooltip>
        <span className="file-node-actions">
          <Tooltip title="复制名称">
            <CopyOutlined
              onClick={(e) => {
                e.stopPropagation();
                copyText(n.title as string, '名称');
              }}
            />
          </Tooltip>
          <Tooltip title="复制路径">
            <span
              className="path-copy"
              onClick={(e) => {
                e.stopPropagation();
                copyText(n.virtualPath, '路径');
              }}
            >
              /
            </span>
          </Tooltip>
          {!isRoot && !n.isDir && (
            <Tooltip title="下载">
              <DownloadOutlined
                onClick={(e) => {
                  e.stopPropagation();
                  void download(
                    `/files/download?root=${n.root}&path=${encodeURIComponent(n.path)}`,
                    n.title as string,
                  ).catch((err) =>
                    message.error(err instanceof Error ? err.message : '下载失败'),
                  );
                }}
              />
            </Tooltip>
          )}
          {!isRoot && (
            <Popconfirm
              title={n.isDir ? '删除该目录及其全部内容？' : '删除该文件？'}
              okText="删除"
              okButtonProps={{ danger: true }}
              cancelText="取消"
              onConfirm={() => void removeEntry(n)}
            >
              <Tooltip title="删除">
                <DeleteOutlined
                  className="file-node-delete"
                  onClick={(e) => e.stopPropagation()}
                />
              </Tooltip>
            </Popconfirm>
          )}
        </span>
      </span>
    );
  };

  return (
    <div className="file-panel">
      <div className="file-panel-header">
        <span className="file-panel-title">
          <FolderOpenFilled style={{ color: '#4f46e5' }} /> 文件空间
        </span>
        <Tooltip title="刷新">
          <Button
            type="text"
            size="small"
            icon={<ReloadOutlined />}
            onClick={() => setTreeKey((k) => k + 1)}
          />
        </Tooltip>
      </div>
      <div className="file-panel-body">
        {empty ? (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={
              <span style={{ color: '#c0c4cc', fontSize: 12.5 }}>
                暂无文件，对话中让助手创建文件或上传附件试试
              </span>
            }
            style={{ marginTop: 48 }}
          />
        ) : (
          <Tree
            key={treeKey}
            treeData={treeData}
            expandedKeys={expandedKeys}
            autoExpandParent={false}
            onExpand={(keys) => setExpandedKeys(keys)}
            loadData={onLoadData}
            titleRender={titleRender}
            selectable={false}
            blockNode
            showLine={false}
          />
        )}
      </div>
      <div className="file-panel-footer">
        {onPreview ? '点击文件名预览 · ' : ''}悬停可复制名称与路径 · 支持下载与删除
      </div>
    </div>
  );
}