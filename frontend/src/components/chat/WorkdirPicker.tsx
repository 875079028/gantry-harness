import { FolderOutlined } from '@ant-design/icons';
import { TreeSelect, Tooltip } from 'antd';
import type { DataNode } from 'antd/es/tree';
import { useCallback, useState, type ComponentProps, type Key, type ReactNode } from 'react';
import { api } from '../../api/client';

/** The node rc-tree hands to loadData (its key is optional until mounted). */
type LoadNode = Parameters<NonNullable<ComponentProps<typeof TreeSelect>['loadData']>>[0];

interface FileEntry {
  name: string;
  path: string; // relative to the workspace root, posix style
  is_dir: boolean;
}

/** Tree node whose value is the workdir sent to the API (relative posix path). */
interface DirNode extends DataNode {
  value: string;
  /** Label for the selection box; the tree itself lists bare names (title). */
  display: ReactNode;
}

// The agent-facing root every conversation starts from. antd renders value=""
// as the placeholder, so the root also travels under a sentinel on change.
const WORKDIR_ROOT = '/workspace';
const ROOT = '/';

const folderIcon = <FolderOutlined style={{ color: '#9ca3af', marginRight: 6 }} />;

/** The path the agent sees for a workdir: the root itself or a sub-directory. */
const virtualPath = (workdir: string) => (workdir ? `${WORKDIR_ROOT}/${workdir}` : WORKDIR_ROOT);

/** Directories only: dot-directories (.git, .venv) are noise for a picker. */
function toNodes(entries: FileEntry[]): DirNode[] {
  return entries
    .filter((entry) => entry.is_dir && !entry.name.startsWith('.'))
    .map((entry) => ({
      key: entry.path,
      value: entry.path,
      title: entry.name,
      // The box names the full path: a bare name is ambiguous once nested.
      display: (
        <>
          {folderIcon}
          {virtualPath(entry.path)}
        </>
      ),
      isLeaf: false,
    }));
}

/** Attach freshly loaded children under the expanded node. */
function withChildren(nodes: DirNode[], key: Key, children: DirNode[]): DirNode[] {
  return nodes.map((node) => {
    if (node.key === key) {
      // Nothing to expand into: drop the switcher so it cannot be clicked again.
      return { ...node, children, isLeaf: children.length === 0 };
    }
    const nested = node.children as DirNode[] | undefined;
    return nested ? { ...node, children: withChildren(nested, key, children) } : node;
  });
}

/** Directory to list when a node expands; the root lists the workspace root. */
const listPath = (node: LoadNode) => (node.key === ROOT ? '' : String(node.key));

export default function WorkdirPicker({
  value,
  onChange,
  disabled = false,
}: {
  /** Current workdir ('' = workspace root). */
  value: string;
  onChange: (workdir: string) => void;
  /** Locked state once the conversation exists: the chip only displays. */
  disabled?: boolean;
}) {
  const [treeData, setTreeData] = useState<DirNode[]>([
    {
      key: ROOT,
      value: ROOT,
      title: WORKDIR_ROOT,
      display: (
        <>
          {folderIcon}
          {WORKDIR_ROOT}
        </>
      ),
      isLeaf: false,
    },
  ]);

  // One level per expansion, like the file panel's tree. A directory that
  // vanished meanwhile lists as empty instead of failing the picker.
  const loadData = useCallback(async (node: LoadNode) => {
    const key = node.key;
    if (key === undefined) return;
    const entries = await api<FileEntry[]>(
      `/files/entries?root=workspace&path=${encodeURIComponent(listPath(node))}`,
    ).catch(() => [] as FileEntry[]);
    setTreeData((tree) => withChildren(tree, key, toNodes(entries)));
  }, []);

  // Sizing lives in CSS (.workdir-select) so the footer bar can flex it on phones.
  const picker = (
    <TreeSelect
      className="workdir-select"
      // The picker sits in the sender footer at the viewport bottom: open
      // upward directly, instead of rendering down first and flipping up.
      placement="topLeft"
      popupMatchSelectWidth={280}
      listHeight={320}
      treeNodeLabelProp="display"
      treeData={treeData}
      treeDefaultExpandedKeys={[ROOT]}
      loadData={loadData}
      value={value || ROOT}
      disabled={disabled}
      onChange={(next) => onChange(next === ROOT ? '' : String(next))}
    />
  );

  return (
    <Tooltip
      title={
        disabled
          ? `本会话工作目录 ${virtualPath(value)}，创建后不可更改`
          : '选择新对话的工作目录（工作区内的子目录）'
      }
    >
      {/* Disabled controls swallow mouse events; a span lets the tooltip show. */}
      <span>{picker}</span>
    </Tooltip>
  );
}
