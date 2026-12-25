import { FileImageOutlined, FileOutlined, FileTextOutlined } from '@ant-design/icons';
import { createContext, useContext, type ReactNode } from 'react';
import { IMAGE_EXTS, type PreviewFile } from '../../utils/files';

/** 正文里的文件链接点击后打开哪里（聊天页传入 openPreview）；
 *  页面没有提供时（如技能说明页）链接退化为纯展示。 */
export const FilePreviewContext = createContext<((file: PreviewFile) => void) | null>(null);

const DOC_EXTS = ['.pdf', '.txt', '.md', '.markdown', '.docx', '.csv', '.log'];

function fileIcon(name: string) {
  const ext = name.slice(name.lastIndexOf('.')).toLowerCase();
  if (IMAGE_EXTS.includes(ext)) return <FileImageOutlined />;
  if (DOC_EXTS.includes(ext)) return <FileTextOutlined />;
  return <FileOutlined />;
}

/** 指向文件空间某文件的链接：外观与普通链接一样可辨识，点击复用文件面板的
 *  预览抽屉（与在文件空间里点文件名完全同一条链路）。 */
export function FileLink({ file, label }: { file: PreviewFile; label?: ReactNode }) {
  const open = useContext(FilePreviewContext);
  const virtualPath = `/${file.root}/${file.path}`;
  const body = (
    <>
      {fileIcon(file.name)}
      <span className="md-file-link-name">{label ?? file.name}</span>
    </>
  );
  if (!open) {
    return (
      <span className="md-file-link static" title={virtualPath}>
        {body}
      </span>
    );
  }
  return (
    <a
      className="md-file-link"
      role="button"
      tabIndex={0}
      title={`${virtualPath} · 点击预览`}
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        open(file);
      }}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          open(file);
        }
      }}
    >
      {body}
    </a>
  );
}
