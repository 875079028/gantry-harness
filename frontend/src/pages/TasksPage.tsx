import {
  ClockCircleOutlined,
  DeleteOutlined,
  EditOutlined,
  MessageOutlined,
  PauseCircleOutlined,
  PlayCircleOutlined,
} from '@ant-design/icons';
import {
  Button,
  Card,
  Col,
  Empty,
  Flex,
  Form,
  Input,
  Modal,
  Popconfirm,
  Row,
  Tag,
  Tooltip,
  Typography,
  message,
} from 'antd';
import dayjs from 'dayjs';
import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import type { ScheduledTask } from '../api/types';
import { useChat } from '../stores/chat';

const RUN_STATUS: Record<string, { color: string; label: string }> = {
  done: { color: 'success', label: '成功' },
  error: { color: 'error', label: '失败' },
  skipped: { color: 'warning', label: '跳过' },
  waiting_user: { color: 'processing', label: '待审批' },
  stopped: { color: 'default', label: '已停止' },
};

interface EditValues {
  name: string;
  cron: string;
  prompt: string;
}

export default function TasksPage() {
  const navigate = useNavigate();
  const selectConversation = useChat((s) => s.selectConversation);
  const [tasks, setTasks] = useState<ScheduledTask[]>([]);
  const [loading, setLoading] = useState(false);
  const [editing, setEditing] = useState<ScheduledTask | null>(null);
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm<EditValues>();

  const refresh = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      setTasks(await api<ScheduledTask[]>('/scheduled-tasks'));
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
    // Keep next/last run times in sync with the backend scheduler's tick.
    const timer = window.setInterval(() => void refresh(true), 30000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const patch = async (task: ScheduledTask, body: Partial<EditValues & { enabled: boolean }>) => {
    try {
      await api(`/scheduled-tasks/${task.id}`, {
        method: 'PATCH',
        body: JSON.stringify(body),
      });
      await refresh(true);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '操作失败');
    }
  };

  const remove = async (task: ScheduledTask) => {
    try {
      await api(`/scheduled-tasks/${task.id}`, { method: 'DELETE' });
      message.success('已删除');
      await refresh(true);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '删除失败');
    }
  };

  const openConversation = (task: ScheduledTask) => {
    navigate('/chat');
    void selectConversation(task.conversation_id);
  };

  const openEdit = (task: ScheduledTask) => {
    setEditing(task);
    form.setFieldsValue({ name: task.name, cron: task.cron, prompt: task.prompt });
  };

  const saveEdit = async () => {
    if (!editing) return;
    const values = await form.validateFields();
    setSaving(true);
    try {
      await api(`/scheduled-tasks/${editing.id}`, {
        method: 'PATCH',
        body: JSON.stringify(values),
      });
      message.success('已保存');
      setEditing(null);
      await refresh(true);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '保存失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div>
      <div style={{ marginBottom: 16 }}>
        <Typography.Title level={4} style={{ margin: 0 }}>
          定时任务
        </Typography.Title>
        <Typography.Text type="secondary" style={{ fontSize: 13 }}>
          在对话中告诉助手「每天早上 9 点…」即可创建；到点自动在对应会话执行，聊天记录即执行记录
        </Typography.Text>
      </div>

      {tasks.length === 0 && !loading ? (
        <Card>
          <Empty
            image={<ClockCircleOutlined style={{ fontSize: 48, color: '#c7d2fe' }} />}
            description={
              <Typography.Text type="secondary">
                暂无定时任务，去对话中让助手创建一个试试
              </Typography.Text>
            }
          />
        </Card>
      ) : (
        <Row gutter={[16, 16]}>
          {tasks.map((task) => {
            const run = task.last_run_status ? RUN_STATUS[task.last_run_status] : null;
            // 一次性任务触发后后端会置 enabled=false，这是「已执行」而非用户暂停。
            const onceDone = task.run_once && !task.enabled && !!task.last_run_at;
            return (
              <Col key={task.id} xs={24} sm={12} lg={8} xl={6}>
                <Card loading={loading} style={{ height: '100%' }} styles={{ body: { padding: 16 } }}>
                  <Flex align="center" gap={8}>
                    <ClockCircleOutlined style={{ color: '#4f46e5', fontSize: 16 }} />
                    <span style={{ fontWeight: 600 }}>{task.name}</span>
                    {!task.enabled && (onceDone ? <Tag>已执行</Tag> : <Tag>已暂停</Tag>)}
                    {task.run_once && <Tag color="blue">一次性</Tag>}
                  </Flex>
                  <div style={{ margin: '10px 0 2px', fontSize: 13 }}>
                    <span style={{ fontWeight: 500 }}>{task.schedule_text || task.cron}</span>
                    {task.schedule_text && (
                      <span style={{ color: '#c0c4cc', fontSize: 12, marginLeft: 8, fontFamily: 'monospace' }}>
                        {task.cron}
                      </span>
                    )}
                  </div>
                  <div style={{ color: '#9ca3af', fontSize: 12 }}>
                    {onceDone
                      ? '一次性任务已执行，不再触发'
                      : task.enabled && task.next_run_at
                        ? `下次：${dayjs(task.next_run_at).format('MM-DD HH:mm')}`
                        : '已暂停，不再触发'}
                  </div>
                  <Tooltip
                    title={task.prompt.length > 500 ? `${task.prompt.slice(0, 500)}…` : task.prompt}
                    mouseEnterDelay={0.5}
                    overlayStyle={{ maxWidth: 480 }}
                  >
                    <p
                      onClick={() => openEdit(task)}
                      style={{
                        color: '#6b7280',
                        fontSize: 12.5,
                        minHeight: 40,
                        margin: '10px 0',
                        cursor: 'pointer',
                        display: '-webkit-box',
                        WebkitLineClamp: 2,
                        WebkitBoxOrient: 'vertical',
                        overflow: 'hidden',
                      }}
                    >
                      {task.prompt}
                    </p>
                  </Tooltip>
                  <Flex justify="space-between" align="center">
                    <span style={{ color: '#c0c4cc', fontSize: 12 }}>
                      {task.last_run_at ? (
                        <>
                          {dayjs(task.last_run_at).format('MM-DD HH:mm')}
                          {run && (
                            <Tag color={run.color} style={{ marginLeft: 6 }}>
                              {run.label}
                            </Tag>
                          )}
                        </>
                      ) : (
                        '尚未执行'
                      )}
                    </span>
                    <Flex align="center" gap={4}>
                      <Tooltip title={task.enabled ? '暂停' : '恢复'}>
                        <Button
                          size="small"
                          type="text"
                          icon={task.enabled ? <PauseCircleOutlined /> : <PlayCircleOutlined />}
                          onClick={() => void patch(task, { enabled: !task.enabled })}
                        />
                      </Tooltip>
                      <Tooltip title="编辑提示词 / 规则">
                        <Button size="small" type="text" icon={<EditOutlined />} onClick={() => openEdit(task)} />
                      </Tooltip>
                      <Tooltip title={`打开对话「${task.conversation_title}」`}>
                        <Button
                          size="small"
                          type="text"
                          icon={<MessageOutlined />}
                          onClick={() => openConversation(task)}
                        />
                      </Tooltip>
                      <Popconfirm
                        title="删除该定时任务？"
                        description="会话与聊天记录不受影响"
                        onConfirm={() => void remove(task)}
                      >
                        <Button size="small" type="text" danger icon={<DeleteOutlined />} />
                      </Popconfirm>
                    </Flex>
                  </Flex>
                </Card>
              </Col>
            );
          })}
        </Row>
      )}

      <Modal
        title={`编辑定时任务「${editing?.name ?? ''}」`}
        open={editing !== null}
        onCancel={() => setEditing(null)}
        onOk={() => void saveEdit()}
        okText="保存"
        confirmLoading={saving}
        destroyOnClose
      >
        <Form form={form} layout="vertical" style={{ marginTop: 16 }}>
          <Form.Item name="name" label="任务名" rules={[{ required: true, message: '请输入任务名' }]}>
            <Input maxLength={64} placeholder="如：每日晨报" />
          </Form.Item>
          <Form.Item
            name="cron"
            label="执行规则（5 段 cron，服务器本地时区）"
            rules={[
              { required: true, message: '请输入 cron 表达式' },
              { pattern: /^\s*\S+(\s+\S+){4}\s*$/, message: '须为 5 段 cron 表达式' },
            ]}
            extra="如 0 9 * * * 表示每天 09:00；0 */2 * * * 表示每 2 小时（最小间隔 1 小时）"
          >
            <Input maxLength={64} placeholder="0 9 * * *" style={{ fontFamily: 'monospace' }} />
          </Form.Item>
          <Form.Item
            name="prompt"
            label="提示词（到点自动发送给助手执行）"
            rules={[{ required: true, message: '请输入提示词' }]}
          >
            <Input.TextArea rows={5} maxLength={32000} placeholder="完整、自包含的执行指令" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
}