/** 文件空间（工作区 + 上传目录）里的一个文件，对应后端 /files/download 的 root/path 参数。 */
export interface PreviewFile {
  root: string;
  path: string;
  name: string;
}

/** 按图片处理的扩展名，与 FilePanel / FilePreviewDrawer 保持一致。 */
export const IMAGE_EXTS = ['.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg'];

function decode(s: string): string {
  try {
    return decodeURIComponent(s);
  } catch {
    return s;
  }
}

function build(root: string, path: string): PreviewFile | null {
  const p = path.replace(/\/+$/, '');
  // 目录片段没有可预览的内容；.. 交给后端拦截，这里直接不渲染成链接。
  if (!p || p.split('/').some((seg) => seg === '..')) return null;
  const name = p.slice(p.lastIndexOf('/') + 1);
  if (!name) return null;
  return { root, path: p, name };
}

/** 把正文里引用的文件路径解析成文件空间的 root/path。

 * 识别 agent 的虚拟路径（/workspace/x.png、uploads/2026/12/a.jpg、带 ./ 的
 * 相对路径——agent 的工作目录就是 /workspace）；外链（带 scheme 或 //
 * 开头）、锚点与空值返回 null。
 */
export function resolveVirtualPath(src: string | undefined): PreviewFile | null {
  if (!src) return null;
  let s = src.trim();
  if (!s || s.startsWith('#') || s.startsWith('//') || /^[a-z][a-z0-9+.-]*:/i.test(s)) {
    return null;
  }
  s = decode(s.split(/[?#]/)[0]);
  if (!s) return null;
  const m = /^(?:\.\/)?\/?(workspace|uploads)\/(.+)$/.exec(s);
  if (m) return build(m[1], m[2]);
  // 没有虚拟根的相对路径按 agent 工作目录（/workspace）解析，但末段必须像
  // 文件名：/settings、/api/... 这类站内路径不该变成文件链接。
  const rel = s.replace(/^\.\//, '').replace(/^\/+/, '');
  return /\/[^/]+\.[A-Za-z0-9]{1,8}$/.test(`/${rel}`) ? build('workspace', rel) : null;
}
