import {
  CloseOutlined,
  DeleteOutlined,
  FileImageOutlined,
  FileTextOutlined,
  LoadingOutlined,
  MessageOutlined,
  PaperClipOutlined,
  PlusOutlined,
  RobotOutlined,
  StopOutlined,
} from '@ant-design/icons';
import { Sender } from '@ant-design/x';
import { Button, Popconfirm, Select, Spin, Tag, Tooltip, Upload, message } from 'antd';
import { useEffect, useRef, useState } from 'react';
import BlocksRenderer from '../../components/chat/BlocksRenderer';
import { api } from '../../api/client';
import type { Message, UploadedFile } from '../../api/types';
import { useChat } from '../../stores/chat';

const ACCEPT = '.png,.jpg,.jpeg,.webp,.gif,.pdf,.txt,.md,.docx';

function FileChip({
  file,
  onRemove,
}: {
  file: Pick<UploadedFile, 'name' | 'kind'>;
  onRemove?: () => void;
}) {
  return (
    <span className="att-chip">
      {file.kind === 'image' ? (
        <FileImageOutlined style={{ color: '#4f46e5' }} />
      ) : (
        <FileTextOutlined style={{ color: '#0891b2' }} />
      )}
      <span className="att-chip-name">{file.name}</span>
      {onRemove && (
        <CloseOutlined className="att-chip-close" onClick={onRemove} />
      )}
    </span>
  );
}

function AssistantMessage({ msg, live }: { msg: Message; live: boolean }) {
  const blocks = msg.blocks_json ?? [];
  return (
    <div className="msg-row msg-assistant">
      <div className="msg-avatar">
        <RobotOutlined />
      </div>
      <div className="msg-body">
        <BlocksRenderer blocks={blocks} live={live && msg.status === 'running'} />
        {msg.status === 'running' && blocks.length === 0 && (
          <span style={{ color: '#9ca3af', fontSize: 13 }}>
            <LoadingOutlined spin /> 正在思考…
          </span>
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
}

export default function ChatPage() {
  const {
    conversations,
    activeId,
    messages,
    models,
    runStatus,
    loadingMessages,
    loadConversations,
    loadModels,
    createConversation,
    selectConversation,
    deleteConversation,
    switchModel,
    send,
    stop,
  } = useChat();

  const [input, setInput] = useState('');
  const [attachments, setAttachments] = useState<UploadedFile[]>([]);
  const [uploadingCount, setUploadingCount] = useState(0);
  const scrollRef = useRef<HTMLDivElement>(null);
  const busy = runStatus !== 'idle';
  const active = conversations.find((c) => c.id === activeId);
  const defaultModel = models.find((m) => m.is_default);
  const currentModelId = active?.model_config_id ?? defaultModel?.id;

  useEffect(() => {
    void loadConversations();
    void loadModels();
  }, [loadConversations, loadModels]);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages]);

  const handleSend = async (text: string) => {
    if (!text.trim() || busy) return;
    if (uploadingCount > 0) {
      message.warning('文件上传中，请稍候');
      return;
    }
    setInput('');
    const pending = attachments;
    setAttachments([]);
    try {
      await send(text, pending);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '发送失败');
    }
  };

  const uploadFile = async (file: File) => {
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
    try {
      await switchModel(modelId);
      message.success('已切换模型，下一轮回答生效');
    } catch (err) {
      message.error(err instanceof Error ? err.message : '切换失败');
    }
  };

  return (
    <div className="chat-page">
      <div className="conv-panel">
        <div className="conv-panel-header">
          <Button
            type="primary"
            icon={<PlusOutlined />}
            block
            onClick={() => void createConversation()}
          >
            新建对话
          </Button>
        </div>
        <div className="conv-list">
          {conversations.map((conv) => (
            <div
              key={conv.id}
              className={`conv-item${conv.id === activeId ? ' active' : ''}`}
              onClick={() => void selectConversation(conv.id)}
            >
              <MessageOutlined style={{ color: '#9ca3af', fontSize: 13 }} />
              <span className="conv-item-title">{conv.title}</span>
              <Popconfirm
                title="删除该会话？"
                description="聊天记录将一并删除"
                onConfirm={(e) => {
                  e?.stopPropagation();
                  void deleteConversation(conv.id).catch((err) =>
                    message.error(err instanceof Error ? err.message : '删除失败'),
                  );
                }}
                onCancel={(e) => e?.stopPropagation()}
              >
                <DeleteOutlined
                  className="conv-item-delete"
                  onClick={(e) => e.stopPropagation()}
                />
              </Popconfirm>
            </div>
          ))}
          {conversations.length === 0 && (
            <div style={{ textAlign: 'center', color: '#c0c4cc', padding: 24, fontSize: 13 }}>
              暂无会话
            </div>
          )}
        </div>
      </div>

      <div className="chat-main">
        <div className="chat-header">
          <span className="chat-header-title">{active?.title ?? '新对话'}</span>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            {runStatus === 'running' && <Tag color="processing">回答中</Tag>}
            {runStatus === 'waiting_user' && <Tag color="warning">等待你的回复</Tag>}
            {busy && (
              <Tooltip title="停止当前回答">
                <Button danger icon={<StopOutlined />} onClick={() => void stop()}>
                  停止
                </Button>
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
          </div>
        </div>

        <div className="chat-messages" ref={scrollRef}>
          {loadingMessages ? (
            <div className="chat-empty">
              <Spin />
            </div>
          ) : !activeId || messages.length === 0 ? (
            <div className="chat-empty">
              <div className="msg-avatar" style={{ width: 52, height: 52, fontSize: 24 }}>
                <RobotOutlined />
              </div>
              <h2>有什么可以帮你？</h2>
              <span>支持任务规划 · 工具调用 · 长期记忆 · 人工审批</span>
              {models.length === 0 && (
                <Tag color="warning" style={{ marginTop: 12 }}>
                  尚未配置对话模型，请先到「设置」页添加
                </Tag>
              )}
            </div>
          ) : (
            messages.map((msg, idx) =>
              msg.role === 'user' ? (
                <div key={msg.id} className="msg-row msg-user">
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
              ) : (
                <AssistantMessage
                  key={msg.id}
                  msg={msg}
                  live={busy && idx === messages.length - 1}
                />
              ),
            )
          )}
        </div>

        <div className="chat-input">
          {(attachments.length > 0 || uploadingCount > 0) && (
            <div className="att-pending">
              {attachments.map((f, i) => (
                <FileChip
                  key={f.id}
                  file={f}
                  onRemove={() => setAttachments((prev) => prev.filter((_, j) => j !== i))}
                />
              ))}
              {uploadingCount > 0 && (
                <span className="att-chip">
                  <LoadingOutlined spin /> 上传中…
                </span>
              )}
            </div>
          )}
          <div className="chat-input-row">
            <Upload
              accept={ACCEPT}
              multiple
              showUploadList={false}
              beforeUpload={(file) => {
                void uploadFile(file as File);
                return false;
              }}
              disabled={busy}
            >
              <Tooltip title="上传图片或文档（png/jpg/webp/gif/pdf/txt/md/docx）">
                <Button
                  icon={<PaperClipOutlined />}
                  disabled={busy}
                  className="attach-btn"
                />
              </Tooltip>
            </Upload>
            <div style={{ flex: 1, minWidth: 0 }}>
              <Sender
                value={input}
                onChange={setInput}
                onSubmit={handleSend}
                loading={runStatus === 'running'}
                onCancel={() => void stop()}
                disabled={runStatus === 'waiting_user'}
                placeholder={
                  runStatus === 'waiting_user'
                    ? '请先在上方回复助手的问题 / 审批'
                    : '输入消息，Enter 发送，Shift+Enter 换行'
                }
              />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}