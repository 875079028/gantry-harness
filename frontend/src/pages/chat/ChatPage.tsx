import {
  FileImageOutlined,
  FileTextOutlined,
  FolderOpenOutlined,
  LoadingOutlined,
  LockOutlined,
  PaperClipOutlined,
  UnlockOutlined,
} from '@ant-design/icons';
import { Sender, Welcome } from '@ant-design/x';
import { Alert, Avatar, Button, Drawer, Flex, Select, Spin, Tag, Tooltip, Upload, message } from 'antd';
import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import BlocksRenderer from '../../components/chat/BlocksRenderer';
import FilePanel from '../../components/chat/FilePanel';
import { api } from '../../api/client';
import type { Message, PermissionMode, UploadedFile } from '../../api/types';
import { useChat } from '../../stores/chat';
import logo from '../../../logo.png';

const IMAGE_ACCEPT = '.png,.jpg,.jpeg,.webp,.gif';
const DOC_ACCEPT = '.pdf,.txt,.md,.docx';
const IMAGE_EXT_RE = /\.(png|jpe?g|webp|gif)$/i;

// Below this width the inline file panel would squeeze the chat column,
// so it moves into a Drawer opened from the chat header.
const NARROW_QUERY = '(max-width: 1100px)';

function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const mql = window.matchMedia(query);
    const onChange = (e: MediaQueryListEvent) => setMatches(e.matches);
    setMatches(mql.matches);
    mql.addEventListener('change', onChange);
    return () => mql.removeEventListener('change', onChange);
  }, [query]);
  return matches;
}

function FileChip({
  file,
  onRemove,
}: {
  file: Pick<UploadedFile, 'name' | 'kind'>;
  onRemove?: () => void;
}) {
  return (
    <Tag
      icon={
        file.kind === 'image' ? (
          <FileImageOutlined style={{ color: '#4f46e5' }} />
        ) : (
          <FileTextOutlined style={{ color: '#0891b2' }} />
        )
      }
      closable={!!onRemove}
      onClose={onRemove}
      style={{ marginInlineEnd: 0 }}
    >
      <span
        style={{
          display: 'inline-block',
          maxWidth: 220,
          overflow: 'hidden',
          textOverflow: 'ellipsis',
          whiteSpace: 'nowrap',
          verticalAlign: 'bottom',
        }}
      >
        {file.name}
      </span>
    </Tag>
  );
}

// History rows keep their message reference across store updates, so memo
// skips re-rendering (and re-parsing markdown for) the whole list per delta.
const UserMessage = memo(function UserMessage({ msg }: { msg: Message }) {
  return (
    <div className="msg-row msg-user">
      <div className="msg-user-wrap">
        {(msg.blocks_json ?? [])
          .filter((b) => b.type === 'attachments')
          .flatMap((b) => (b.type === 'attachments' ? b.files : []))
          .map((f) => (
            <FileChip key={f.id} file={f} />
          ))}
        <div className="msg-user-bubble">{msg.content}</div>
      </div>
    </div>
  );
});

const AssistantMessage = memo(function AssistantMessage({ msg, live }: { msg: Message; live: boolean }) {
  const blocks = msg.blocks_json ?? [];
  // Stable identity so memoized block cards survive live-message re-renders.
  const source = useMemo(
    () => ({ conversationId: msg.conversation_id, messageId: msg.id }),
    [msg.conversation_id, msg.id],
  );
  return (
    <div className="msg-row msg-assistant">
      <Avatar src={logo} shape="square" size={32} style={{ flexShrink: 0 }} />
      <div className="msg-body">
        <BlocksRenderer blocks={blocks} live={live && msg.status === 'running'} source={source} />
        {msg.status === 'running' && blocks.length === 0 && (
          <span style={{ color: '#9ca3af', fontSize: 13 }}>
            <LoadingOutlined spin /> 正在思考…
          </span>
        )}
        {msg.status === 'done' && blocks.length === 0 && (
          <Alert
            type="warning"
            showIcon
            message="模型未返回任何内容，可能触发了内容安全过滤。请调整提问方式后重试。"
            style={{ margin: '6px 0' }}
          />
        )}
        {msg.status === 'error' && (
          <div style={{ color: '#ef4444', fontSize: 13, marginTop: 6 }}>
            回答出错：{msg.error ?? '未知错误'}
          </div>
        )}
        <div className="msg-meta">
          {msg.status === 'running' && (
            <span>
              <LoadingOutlined spin /> 生成中
            </span>
          )}
          {msg.status === 'stopped' && <Tag>已停止</Tag>}
          {msg.status === 'done' && msg.usage_json && (
            <span>tokens: {msg.usage_json.total_tokens}</span>
          )}
        </div>
      </div>
    </div>
  );
});

export default function ChatPage() {
  const {
    conversations,
    activeId,
    messages,
    models,
    runStatus,
    loadingMessages,
    msgHasMore,
    loadingMoreMessages,
    loadMoreMessages,
    draftPermissionMode,
    draftModelConfigId,
    loadModels,
    patchConversation,
    setDraftPermissionMode,
    setDraftModelConfigId,
    send,
    stop,
    checkBackendRun,
  } = useChat();

  const [input, setInput] = useState('');
  const [attachments, setAttachments] = useState<UploadedFile[]>([]);
  const [uploadingCount, setUploadingCount] = useState(0);
  const [filesOpen, setFilesOpen] = useState(false);
  const narrow = useMediaQuery(NARROW_QUERY);
  const scrollRef = useRef<HTMLDivElement>(null);
  // Stick-to-bottom: follow streaming output only while the user stays near
  // the bottom; scrolling up to read history must not be yanked back down.
  const stickToBottomRef = useRef(true);
  // Distance-from-bottom captured before prepending an older page; restoring
  // it after render keeps the viewport parked on the same messages.
  const prependAnchorRef = useRef<number | null>(null);
  const busy = runStatus !== 'idle';
  const active = conversations.find((c) => c.id === activeId);
  const defaultModel = models.find((m) => m.is_default);
  const currentModelId = active?.model_config_id ?? draftModelConfigId ?? defaultModel?.id;
  const currentModel = models.find((m) => m.id === currentModelId);
  // null = legacy config without declared modalities; keep image support.
  const supportsImage = (currentModel?.input_modalities ?? ['text', 'image']).includes('image');
  const permissionMode: PermissionMode = active?.permission_mode ?? draftPermissionMode;

  useEffect(() => {
    void loadModels();
  }, [loadModels]);

  // Scheduled tasks fire server-side: while this conversation sits idle,
  // poll for a backend-triggered run so it streams in without a refresh.
  useEffect(() => {
    if (activeId === null) return;
    const timer = window.setInterval(() => void checkBackendRun(), 15000);
    return () => window.clearInterval(timer);
  }, [activeId, checkBackendRun]);

  useEffect(() => {
    stickToBottomRef.current = true;
    prependAnchorRef.current = null;
  }, [activeId]);

  useLayoutEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    if (prependAnchorRef.current !== null) {
      el.scrollTop = el.scrollHeight - prependAnchorRef.current;
      prependAnchorRef.current = null;
    } else if (stickToBottomRef.current) {
      el.scrollTop = el.scrollHeight;
    }
    // A page too short to overflow has no scrollbar to trigger top-paging:
    // keep fetching older pages until it fills the viewport or history ends.
    const s = useChat.getState();
    if (
      s.messages.length > 0 &&
      !s.loadingMessages &&
      s.msgHasMore &&
      !s.loadingMoreMessages &&
      el.scrollHeight <= el.clientHeight + 1
    ) {
      prependAnchorRef.current = el.scrollHeight - el.scrollTop;
      void s.loadMoreMessages().catch(() => {
        prependAnchorRef.current = null;
      });
    }
  }, [messages]);

  const onMessagesScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    stickToBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
    if (
      el.scrollTop < 40 &&
      msgHasMore &&
      !loadingMoreMessages &&
      prependAnchorRef.current === null
    ) {
      prependAnchorRef.current = el.scrollHeight - el.scrollTop;
      void loadMoreMessages().catch(() => {
        prependAnchorRef.current = null;
      });
    }
  };

  const handleSend = async (text: string) => {
    if (!text.trim() || busy) return;
    if (uploadingCount > 0) {
      message.warning('文件上传中，请稍候');
      return;
    }
    setInput('');
    stickToBottomRef.current = true;
    const pending = attachments;
    setAttachments([]);
    try {
      await send(text, pending);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '发送失败');
    }
  };

  const uploadFile = async (file: File) => {
    if (!supportsImage && IMAGE_EXT_RE.test(file.name)) {
      message.warning('当前模型不支持图片输入，可更换支持图像的模型');
      return;
    }
    setUploadingCount((n) => n + 1);
    try {
      const form = new FormData();
      form.append('file', file);
      const uploaded = await api<UploadedFile>('/uploads', {
        method: 'POST',
        body: form,
      });
      setAttachments((prev) => [...prev, uploaded]);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '上传失败');
    } finally {
      setUploadingCount((n) => n - 1);
    }
  };

  const handleSwitchModel = async (modelId: number) => {
    // No conversation yet: remember the pick for createConversation.
    if (!active) {
      setDraftModelConfigId(modelId);
      return;
    }
    try {
      await patchConversation({ model_config_id: modelId });
      message.success('已切换模型，下一轮回答生效');
    } catch (err) {
      message.error(err instanceof Error ? err.message : '切换失败');
    }
  };

  const handleSwitchMode = async (mode: PermissionMode) => {
    if (!active) {
      setDraftPermissionMode(mode);
      return;
    }
    try {
      await patchConversation({ permission_mode: mode });
      message.success(
        mode === 'allow_all' ? '已允许所有权限，敏感操作将自动执行' : '已切换为按安全设置'
      );
    } catch (err) {
      message.error(err instanceof Error ? err.message : '切换失败');
    }
  };

  return (
    <div className="chat-page">
      {!narrow && <FilePanel />}
      <div className="chat-main">
        <div className="chat-header">
          <span className="chat-header-title">{active?.title ?? '新对话'}</span>
          <Flex align="center" gap={10}>
            {runStatus === 'running' && <Tag color="processing">回答中</Tag>}
            {runStatus === 'waiting_user' && <Tag color="warning">等待你的回复</Tag>}
            {narrow && (
              <Tooltip title="文件空间">
                <Button
                  type="text"
                  icon={<FolderOpenOutlined />}
                  onClick={() => setFilesOpen(true)}
                />
              </Tooltip>
            )}
            <Tooltip title={busy ? '回答进行中，不能切换模型' : '切换本会话使用的大模型'}>
              <Select
                style={{ width: 200 }}
                placeholder="选择模型"
                value={currentModelId}
                disabled={busy || models.length === 0}
                onChange={handleSwitchModel}
                options={models.map((m) => ({
                  value: m.id,
                  label: m.is_default ? `${m.name}（默认）` : m.name,
                }))}
                notFoundContent="请先在设置中添加模型"
              />
            </Tooltip>
          </Flex>
        </div>

        <div className="chat-messages" ref={scrollRef} onScroll={onMessagesScroll}>
          {loadingMessages ? (
            <div className="chat-empty">
              <Spin />
            </div>
          ) : !activeId || messages.length === 0 ? (
            <div className="chat-empty">
              <Welcome
                variant="borderless"
                icon={<Avatar src={logo} shape="square" size={52} />}
                title="有什么可以帮你？"
                description="支持任务规划 · 工具调用 · 文档、数据处理 · 代码开发"
              />
              {models.length === 0 && (
                <Tag color="warning" style={{ marginTop: 12 }}>
                  尚未配置对话模型，请先到「设置」页添加
                </Tag>
              )}
            </div>
          ) : (
            <>
              {loadingMoreMessages && (
                <Flex justify="center" style={{ padding: '4px 0 8px' }}>
                  <Spin size="small" />
                </Flex>
              )}
              {messages.map((msg, idx) =>
                msg.role === 'user' ? (
                  <UserMessage key={msg.id} msg={msg} />
                ) : (
                  <AssistantMessage
                    key={msg.id}
                    msg={msg}
                    live={busy && idx === messages.length - 1}
                  />
                ),
              )}
            </>
          )}
        </div>

        <div className="chat-input">
          {(attachments.length > 0 || uploadingCount > 0) && (
            <Flex wrap gap={6} style={{ marginBottom: 8 }}>
              {attachments.map((f, i) => (
                <FileChip
                  key={f.id}
                  file={f}
                  onRemove={() => setAttachments((prev) => prev.filter((_, j) => j !== i))}
                />
              ))}
              {uploadingCount > 0 && (
                <Tag icon={<LoadingOutlined spin />} style={{ marginInlineEnd: 0 }}>
                  上传中…
                </Tag>
              )}
            </Flex>
          )}
          <Sender
            value={input}
            onChange={setInput}
            onSubmit={handleSend}
            loading={busy}
            onCancel={() =>
              void stop().catch((err) =>
                message.error(err instanceof Error ? err.message : '停止失败'),
              )
            }
            onPasteFile={(file) => void uploadFile(file)}
            placeholder={
              runStatus === 'waiting_user'
                ? '请先在上方回复助手的问题 / 审批'
                : '输入消息，Enter 发送，Shift+Enter 换行，可粘贴文件'
            }
            prefix={
              // Sender's content onMouseDown force-focuses its textarea, which
              // blurs the Select and closes its dropdown. Stop the bubble so
              // prefix controls keep their own focus.
              <Flex align="center" gap={2} onMouseDown={(e) => e.stopPropagation()}>
                <Upload
                  accept={supportsImage ? `${IMAGE_ACCEPT},${DOC_ACCEPT}` : DOC_ACCEPT}
                  multiple
                  showUploadList={false}
                  beforeUpload={(file) => {
                    void uploadFile(file as File);
                    return false;
                  }}
                  disabled={busy}
                >
                  <Tooltip
                    title={
                      supportsImage
                        ? '上传图片或文档（png/jpg/webp/gif/pdf/txt/md/docx）'
                        : '当前模型仅支持文档（pdf/txt/md/docx）'
                    }
                  >
                    <Button
                      type="text"
                      icon={<PaperClipOutlined />}
                      disabled={busy}
                      className="attach-btn"
                    />
                  </Tooltip>
                </Upload>
                {/* Mode hint lives inside the dropdown footer: a wrapping Tooltip
                    would fight with the dropdown popup and break selection. */}
                <Select<PermissionMode>
                  className="mode-select"
                  variant="borderless"
                  size="small"
                  style={{ width: 132 }}
                  popupMatchSelectWidth={false}
                  value={permissionMode}
                  disabled={busy}
                  onChange={(mode) => void handleSwitchMode(mode)}
                  popupRender={(menu) => (
                    <>
                      {menu}
                      <div
                        style={{
                          borderTop: '1px solid #f3f4f6',
                          padding: '6px 12px',
                          fontSize: 12,
                          color: '#9ca3af',
                          maxWidth: 260,
                        }}
                      >
                        {permissionMode === 'allow_all'
                          ? '跳过所有审批自动执行（上传/技能目录仍只读）'
                          : '是否审批由「设置 → 安全设置」中的策略决定'}
                      </div>
                    </>
                  )}
                  options={[
                    {
                      value: 'ask',
                      label: (
                        <span>
                          <LockOutlined style={{ marginRight: 5 }} />
                          按安全设置
                        </span>
                      ),
                    },
                    {
                      value: 'allow_all',
                      label: (
                        <span>
                          <UnlockOutlined style={{ marginRight: 5 }} />
                          允许所有权限
                        </span>
                      ),
                    },
                  ]}
                />
              </Flex>
            }
          />
        </div>
      </div>
      {narrow && (
        <Drawer
          rootClassName="file-panel-drawer"
          placement="right"
          width={340}
          open={filesOpen}
          onClose={() => setFilesOpen(false)}
          closable={false}
          styles={{ body: { padding: 0 } }}
        >
          <FilePanel />
        </Drawer>
      )}
    </div>
  );
}