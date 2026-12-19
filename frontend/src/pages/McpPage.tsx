import {
  ApiOutlined,
  DeleteOutlined,
  EditOutlined,
  ExperimentOutlined,
  PlusOutlined,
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
  Select,
  Switch,
  Tag,
  Tooltip,
  Typography,
  message,
  notification,
} from 'antd';
import { useCallback, useEffect, useState } from 'react';
import { api } from '../api/client';
import type { McpServer, McpTestResult, McpTransport } from '../api/types';
import { useAuth } from '../stores/auth';

const TRANSPORT_LABEL: Record<McpTransport, string> = {
  stdio: 'stdio（本地进程）',
  sse: 'SSE（HTTP）',
  streamable_http: 'Streamable HTTP',
};

const TRANSPORT_COLOR: Record<McpTransport, string> = {
  stdio: 'geekblue',
  sse: 'cyan',
  streamable_http: 'purple',
};

interface McpFormValues {
  name: string;
  transport: McpTransport;
  command?: string;
  args?: string;
  env?: string;
  url?: string;
  headers?: string;
  enabled: boolean;
}

function parseJsonField(raw: string | undefined, label: string): Record<string, string> {
  if (!raw?.trim()) return {};
  const parsed = JSON.parse(raw);
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
    throw new Error(`${label} 必须是 JSON 对象`);
  }
  return parsed;
}

export default function McpPage() {
  const user = useAuth((s) => s.user);
  const isAdmin = user?.role === 'admin';
  const [servers, setServers] = useState<McpServer[]>([]);
  const [loading, setLoading] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<McpServer | null>(null);
  const [saving, setSaving] = useState(false);
  const [testingId, setTestingId] = useState<number | null>(null);
  const [form] = Form.useForm<McpFormValues>();
  const transport = Form.useWatch('transport', form);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      setServers(await api<McpServer[]>('/mcp-servers'));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const openCreate = () => {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({ transport: 'streamable_http', enabled: true });
    setModalOpen(true);
  };

  const openEdit = (server: McpServer) => {
    setEditing(server);
    const cfg = server.config_json;
    form.setFieldsValue({
      name: server.name,
      transport: server.transport,
      command: cfg.command,
      args: cfg.args?.join('\n'),
      env: cfg.env && Object.keys(cfg.env).length ? JSON.stringify(cfg.env, null, 2) : undefined,
      url: cfg.url,
      headers:
        cfg.headers && Object.keys(cfg.headers).length
          ? JSON.stringify(cfg.headers, null, 2)
          : undefined,
      enabled: server.enabled,
    });
    setModalOpen(true);
  };

  const save = async () => {
    const values = await form.validateFields();
    let config: McpServer['config_json'];
    try {
      if (values.transport === 'stdio') {
        config = {
          command: values.command?.trim(),
          args: (values.args ?? '')
            .split('\n')
            .map((s) => s.trim())
            .filter(Boolean),
          env: parseJsonField(values.env, '环境变量'),
        };
      } else {
        config = {
          url: values.url?.trim(),
          headers: parseJsonField(values.headers, 'Headers'),
        };
      }
    } catch (err) {
      message.error(err instanceof Error ? err.message : '配置格式错误');
      return;
    }
    setSaving(true);
    try {
      const payload = {
        name: values.name,
        transport: values.transport,
        config_json: config,
        enabled: values.enabled,
      };
      if (editing) {
        await api(`/mcp-servers/${editing.id}`, {
          method: 'PATCH',
          body: JSON.stringify(payload),
        });
      } else {
        await api('/mcp-servers', { method: 'POST', body: JSON.stringify(payload) });
      }
      message.success(editing ? '已保存' : '已添加');
      setModalOpen(false);
      await refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const toggle = async (server: McpServer, enabled: boolean) => {
    try {
      await api(`/mcp-servers/${server.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ enabled }),
      });
      await refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '操作失败');
    }
  };

  const remove = async (server: McpServer) => {
    try {
      await api(`/mcp-servers/${server.id}`, { method: 'DELETE' });
      message.success('已删除');
      await refresh();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '删除失败');
    }
  };

  const runTest = async (server: McpServer) => {
    setTestingId(server.id);
    try {
      const result = await api<McpTestResult>(`/mcp-servers/${server.id}/test`, {
        method: 'POST',
      });
      notification[result.ok ? 'success' : 'error']({
        message: result.ok ? `${server.name} 连接成功` : `${server.name} 连接失败`,
        description: (
          <div style={{ fontSize: 12 }}>
            <div>{result.detail}</div>
            {result.tools.length > 0 && (
              <div style={{ color: '#9ca3af', marginTop: 4 }}>
                工具：{result.tools.join('、')}
              </div>
            )}
          </div>
        ),
        placement: 'bottomRight',
      });
    } catch (err) {
      message.error(err instanceof Error ? err.message : '测试失败');
    } finally {
      setTestingId(null);
    }
  };

  const summary = (server: McpServer) =>
    server.transport === 'stdio'
      ? [server.config_json.command, ...(server.config_json.args ?? [])].join(' ')
      : server.config_json.url ?? '';

  return (
    <div>
      <Flex justify="space-between" align="center" style={{ marginBottom: 16 }}>
        <div>
          <Typography.Title level={4} style={{ margin: 0 }}>
            已安装 MCP
          </Typography.Title>
          <Typography.Text type="secondary" style={{ fontSize: 13 }}>
            启用的 MCP 服务工具会注入所有对话；连接失败不影响正常聊天
          </Typography.Text>
        </div>
        {isAdmin && (
          <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
            添加 MCP
          </Button>
        )}
      </Flex>

      {servers.length === 0 && !loading ? (
        <Card>
          <Empty
            image={<ApiOutlined style={{ fontSize: 48, color: '#c7d2fe' }} />}
            description={
              <Typography.Text type="secondary">暂无 MCP 服务</Typography.Text>
            }
          />
        </Card>
      ) : (
        <Row gutter={[16, 16]}>
          {servers.map((server) => (
            <Col key={server.id} xs={24} sm={12} lg={8} xl={6}>
              <Card loading={loading} style={{ height: '100%' }} styles={{ body: { padding: 16 } }}>
                <Flex align="center" gap={8}>
                  <ApiOutlined style={{ color: '#4f46e5', fontSize: 16 }} />
                  <span style={{ fontWeight: 600 }}>{server.name}</span>
                  <Tag color={TRANSPORT_COLOR[server.transport]}>{server.transport}</Tag>
                </Flex>
                <Tooltip title={summary(server)}>
                  <p
                    style={{
                      color: '#6b7280',
                      fontSize: 12,
                      fontFamily: 'monospace',
                      minHeight: 36,
                      margin: '10px 0',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap',
                    }}
                  >
                    {summary(server) || '（无地址）'}
                  </p>
                </Tooltip>
                <Flex justify="space-between" align="center">
                  {!server.enabled ? <Tag>已禁用</Tag> : <span />}
                  {isAdmin && (
                    <Flex align="center" gap={6}>
                      <Tooltip title="连接测试">
                        <Button
                          size="small"
                          type="text"
                          icon={<ExperimentOutlined />}
                          loading={testingId === server.id}
                          onClick={() => void runTest(server)}
                        />
                      </Tooltip>
                      <Switch
                        size="small"
                        checked={server.enabled}
                        onChange={(checked) => void toggle(server, checked)}
                      />
                      <Button size="small" type="text" icon={<EditOutlined />} onClick={() => openEdit(server)} />
                      <Popconfirm title="删除该 MCP 服务？" onConfirm={() => void remove(server)}>
                        <Button size="small" type="text" danger icon={<DeleteOutlined />} />
                      </Popconfirm>
                    </Flex>
                  )}
                </Flex>
              </Card>
            </Col>
          ))}
        </Row>
      )}

      <Modal
        title={editing ? '编辑 MCP 服务' : '添加 MCP 服务'}
        open={modalOpen}
        onCancel={() => setModalOpen(false)}
        onOk={() => void save()}
        confirmLoading={saving}
        width={560}
        destroyOnClose
      >
        <Form form={form} layout="vertical" style={{ marginTop: 16 }}>
          <Form.Item
            name="name"
            label="名称"
            rules={[
              { required: true, message: '请输入名称' },
              { pattern: /^[\w.-]+$/, message: '仅限字母、数字、下划线、点、横线' },
            ]}
          >
            <Input placeholder="如：filesystem" disabled={!!editing} />
          </Form.Item>
          <Form.Item name="transport" label="协议" rules={[{ required: true }]}>
            <Select
              options={(Object.keys(TRANSPORT_LABEL) as McpTransport[]).map((t) => ({
                value: t,
                label: TRANSPORT_LABEL[t],
              }))}
            />
          </Form.Item>
          {transport === 'stdio' ? (
            <>
              <Form.Item
                name="command"
                label="命令"
                rules={[{ required: true, message: 'stdio 必须填写命令' }]}
              >
                <Input placeholder="如：npx / uvx / python" />
              </Form.Item>
              <Form.Item name="args" label="参数（每行一个）">
                <Input.TextArea rows={3} placeholder={'-y\n@modelcontextprotocol/server-filesystem\n/tmp'} />
              </Form.Item>
              <Form.Item name="env" label="环境变量（JSON 对象，可选）">
                <Input.TextArea rows={2} placeholder='{"API_KEY": "..."}' style={{ fontFamily: 'monospace' }} />
              </Form.Item>
            </>
          ) : (
            <>
              <Form.Item
                name="url"
                label="服务地址"
                rules={[
                  { required: true, message: '请填写服务地址' },
                  { pattern: /^https?:\/\//, message: '须以 http(s):// 开头' },
                ]}
              >
                <Input placeholder="https://example.com/mcp" />
              </Form.Item>
              <Form.Item name="headers" label="Headers（JSON 对象，可选）">
                <Input.TextArea rows={2} placeholder='{"Authorization": "Bearer ..."}' style={{ fontFamily: 'monospace' }} />
              </Form.Item>
            </>
          )}
          <Form.Item name="enabled" label="启用" valuePropName="checked">
            <Switch />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
}