import {
  BulbOutlined,
  CheckCircleFilled,
  ClockCircleOutlined,
  CloseCircleFilled,
  LoadingOutlined,
  MinusCircleFilled,
  OrderedListOutlined,
  QuestionCircleOutlined,
  RobotOutlined,
  SafetyOutlined,
  ToolOutlined,
} from '@ant-design/icons';
import { Alert, Button, Collapse, Flex, Input, Modal, Tag, message } from 'antd';
import { useEffect, useRef, useState } from 'react';
import type { Block, BlockStatus } from '../../api/types';
import { useChat } from '../../stores/chat';
import Markdown from './Markdown';

function StatusIcon({ status }: { status: BlockStatus }) {
  switch (status) {
    case 'running':
      return <LoadingOutlined style={{ color: '#4f46e5' }} spin />;
    case 'ok':
      return <CheckCircleFilled style={{ color: '#10b981' }} />;
    case 'error':
      return <CloseCircleFilled style={{ color: '#ef4444' }} />;
    case 'stopped':
      return <MinusCircleFilled style={{ color: '#9ca3af' }} />;
  }
}

function ReasoningBlock({ text, live }: { text: string; live: boolean }) {
  const textRef = useRef<HTMLDivElement>(null);
  // 流式期间滚动条始终贴底，展示最新思考内容。
  useEffect(() => {
    const el = textRef.current;
    if (el && live) el.scrollTop = el.scrollHeight;
  }, [text, live]);
  return (
    <Collapse
      ghost
      size="small"
      className="block-reasoning"
      defaultActiveKey={live ? ['reasoning'] : []}
      items={[
        {
          key: 'reasoning',
          label: (
            <span className="block-reasoning-label">
              <BulbOutlined /> 深度思考{live ? '中…' : ''}
            </span>
          ),
          children: (
            <div className="block-reasoning-text" ref={textRef}>
              {text || '…'}
            </div>
          ),
        },
      ]}
    />
  );
}

function ToolBlock({ block }: { block: Extract<Block, { type: 'tool' }> }) {
  return (
    <Collapse
      ghost
      size="small"
      className="block-tool"
      items={[
        {
          key: 'tool',
          label: (
            <Flex align="center" gap={8}>
              <StatusIcon status={block.status} />
              <ToolOutlined style={{ color: '#9ca3af' }} />
              <span className="block-tool-name">{block.name}</span>
              {block.kind !== 'tool' && <Tag>{block.kind}</Tag>}
              <span className="block-tool-duration">
                {block.status === 'running' ? '执行中…' : `${block.duration_ms ?? 0} ms`}
              </span>
            </Flex>
          ),
          children: (
            <div className="block-tool-detail">
              <div style={{ color: '#9ca3af' }}>参数</div>
              <pre>{JSON.stringify(block.args, null, 2)}</pre>
              {block.result !== undefined && (
                <>
                  <div style={{ color: '#9ca3af', marginTop: 8 }}>
                    结果{block.result_truncated ? '（已截断）' : ''}
                  </div>
                  <pre>{block.result || '(空)'}</pre>
                </>
              )}
            </div>
          ),
        },
      ]}
    />
  );
}

function PlanBlock({ block, live }: { block: Extract<Block, { type: 'plan' }>; live: boolean }) {
  return (
    <div className="block-plan">
      <div className="block-plan-title">
        <OrderedListOutlined /> 任务规划
      </div>
      {block.todos.map((todo, i) => (
        <div
          key={i}
          className={`block-plan-item${todo.status === 'completed' ? ' completed' : ''}`}
        >
          {todo.status === 'completed' ? (
            <CheckCircleFilled style={{ color: '#10b981', marginTop: 3 }} />
          ) : todo.status === 'in_progress' && live ? (
            <LoadingOutlined style={{ color: '#4f46e5', marginTop: 3 }} spin />
          ) : (
            <ClockCircleOutlined style={{ color: '#d1d5db', marginTop: 3 }} />
          )}
          <span>{todo.content}</span>
        </div>
      ))}
    </div>
  );
}

function InterruptCard({ block }: { block: Extract<Block, { type: 'interrupt' }> }) {
  const resumeInterrupt = useChat((s) => s.resumeInterrupt);
  // Structured questions (one input each); old blocks fall back to the prompt text.
  const questions =
    block.kind === 'user_input'
      ? block.questions?.length
        ? block.questions
        : [block.prompt ?? '']
      : [];
  const [answers, setAnswers] = useState<string[]>(() => questions.map(() => ''));
  const [editOpen, setEditOpen] = useState(false);
  const [editJson, setEditJson] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const act = async (
    decision: 'approve' | 'reject' | 'edit' | 'answer',
    extra?: { answer?: string; edited_args?: Record<string, unknown> },
  ) => {
    setSubmitting(true);
    try {
      await resumeInterrupt(block.interrupt_id, decision, extra);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '提交失败');
    } finally {
      setSubmitting(false);
    }
  };

  const decisionLabel: Record<string, string> = {
    approve: '已批准',
    reject: '已拒绝',
    edit: '已修改参数',
    answer: '已回答',
    expired: '已失效（服务重启）',
  };

  return (
    <div className={`block-interrupt${block.resolved ? ' resolved' : ''}`}>
      <div className="block-interrupt-title">
        {block.kind === 'user_input' ? <QuestionCircleOutlined /> : <SafetyOutlined />}
        {block.kind === 'user_input' ? '助手向你提问' : '操作审批'}
        {block.resolved && (
          <Tag
            color={
              block.decision === 'reject'
                ? 'red'
                : block.decision === 'expired'
                  ? 'default'
                  : 'green'
            }
          >
            {decisionLabel[block.decision ?? ''] ?? block.decision}
          </Tag>
        )}
      </div>

      {block.kind === 'user_input' ? (
        <>
          {block.resolved ? (
            <>
              {questions.map((q, i) => (
                <div
                  key={i}
                  style={{ fontSize: 13.5, marginBottom: 4, whiteSpace: 'pre-wrap' }}
                >
                  {questions.length > 1 ? `${i + 1}. ${q}` : q}
                </div>
              ))}
              {block.answer && (
                <div
                  style={{ fontSize: 13, color: '#6b7280', whiteSpace: 'pre-wrap', marginTop: 6 }}
                >
                  你的回答：{block.answer}
                </div>
              )}
            </>
          ) : (
            <>
              {questions.map((q, i) => (
                <div key={i} style={{ marginBottom: 10 }}>
                  <div style={{ fontSize: 13.5, marginBottom: 6, whiteSpace: 'pre-wrap' }}>
                    {questions.length > 1 ? `${i + 1}. ${q}` : q}
                  </div>
                  <Input.TextArea
                    value={answers[i] ?? ''}
                    onChange={(e) =>
                      setAnswers((prev) =>
                        questions.map((_, j) => (j === i ? e.target.value : (prev[j] ?? ''))),
                      )
                    }
                    placeholder="输入你的回答…"
                    autoSize={{ minRows: 1, maxRows: 4 }}
                  />
                </div>
              ))}
              <Flex justify="flex-end">
                <Button
                  type="primary"
                  loading={submitting}
                  disabled={questions.some((_, i) => !(answers[i] ?? '').trim())}
                  onClick={() => {
                    const trimmed = questions.map((_, i) => (answers[i] ?? '').trim());
                    // Single answer goes verbatim; multiple answers are numbered
                    // to match the question order the model sees.
                    const combined =
                      trimmed.length === 1
                        ? trimmed[0]
                        : trimmed.map((a, i) => `${i + 1}. ${a}`).join('\n');
                    void act('answer', { answer: combined });
                  }}
                >
                  回答
                </Button>
              </Flex>
            </>
          )}
        </>
      ) : (
        <>
          {(block.requests ?? []).map((req, i) => (
            <div key={i} style={{ marginBottom: 8 }}>
              <div style={{ fontSize: 13 }}>
                请求执行 <b style={{ fontFamily: 'monospace' }}>{req.tool_name}</b>
                {req.description ? `：${req.description}` : ''}
              </div>
              <pre
                style={{
                  background: '#fff',
                  border: '1px solid #f3f4f6',
                  borderRadius: 8,
                  padding: '6px 10px',
                  fontSize: 12,
                  maxHeight: 160,
                  overflow: 'auto',
                  margin: '6px 0 0',
                  whiteSpace: 'pre-wrap',
                  wordBreak: 'break-all',
                }}
              >
                {JSON.stringify(req.args, null, 2)}
              </pre>
            </div>
          ))}
          {!block.resolved && (
            <Flex gap={8} style={{ marginTop: 10 }}>
              <Button type="primary" loading={submitting} onClick={() => act('approve')}>
                批准
              </Button>
              <Button danger loading={submitting} onClick={() => act('reject')}>
                拒绝
              </Button>
              <Button
                loading={submitting}
                onClick={() => {
                  setEditJson(JSON.stringify(block.requests?.[0]?.args ?? {}, null, 2));
                  setEditOpen(true);
                }}
              >
                修改参数
              </Button>
            </Flex>
          )}
          <Modal
            title="修改工具参数"
            open={editOpen}
            onCancel={() => setEditOpen(false)}
            onOk={() => {
              try {
                const args = JSON.parse(editJson);
                setEditOpen(false);
                void act('edit', { edited_args: args });
              } catch {
                message.error('参数不是合法 JSON');
              }
            }}
          >
            <Input.TextArea
              value={editJson}
              onChange={(e) => setEditJson(e.target.value)}
              rows={10}
              style={{ fontFamily: 'monospace', fontSize: 12 }}
            />
          </Modal>
        </>
      )}
    </div>
  );
}

function BlockView({
  block,
  allBlocks,
  live,
}: {
  block: Block;
  allBlocks: Block[];
  live: boolean;
}) {
  switch (block.type) {
    case 'reasoning':
      return <ReasoningBlock text={block.text} live={live} />;
    case 'text':
      return <Markdown text={block.text} />;
    case 'notice':
      return <Alert type="warning" showIcon message={block.text} style={{ margin: '6px 0' }} />;
    case 'tool':
      return <ToolBlock block={block} />;
    case 'plan':
      return <PlanBlock block={block} live={live} />;
    case 'interrupt':
      return <InterruptCard block={block} />;
    case 'subagent': {
      const children = allBlocks.filter((b) => b.parent_block_id === block.id);
      return (
        <div className="block-subagent">
          <div className="block-subagent-title">
            <StatusIcon status={block.status} />
            <RobotOutlined /> 子智能体 · {block.name}
          </div>
          {block.description && <div className="block-subagent-desc">{block.description}</div>}
          {children.length > 0 && (
            <div className="block-children">
              {children.map((child) => (
                <BlockView key={child.id} block={child} allBlocks={allBlocks} live={live} />
              ))}
            </div>
          )}
        </div>
      );
    }
  }
}

export default function BlocksRenderer({ blocks, live }: { blocks: Block[]; live: boolean }) {
  const topLevel = blocks.filter((b) => !b.parent_block_id);
  return (
    <>
      {topLevel.map((block) => (
        <BlockView key={block.id} block={block} allBlocks={blocks} live={live} />
      ))}
    </>
  );
}