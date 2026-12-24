import {
  ApiOutlined,
  DeleteOutlined,
  EditOutlined,
  ExperimentOutlined,
  PlusOutlined,
  ReloadOutlined,
  ToolOutlined,
} from '@ant-design/icons';
import {
  Alert,
  Badge,
  Button,
  Card,
  Col,
  Collapse,
  Descriptions,
  Drawer,
  Empty,
  Flex,
  Form,
  Input,
  Modal,
  Popconfirm,
  Row,
  Select,
  Space,
  Spin,
  Switch,
  Table,
  Tag,
  Tooltip,
  Typography,
  message,
} from 'antd';
import dayjs from 'dayjs';
import { useCallback, useEffect, useState } from 'react';
import { api } from '../api/client';
import type {
  McpServer,
  McpTestResult,
  McpToolInfo,
  McpToolsResult,
  McpTransport,
} from '../api/types';
import { useAuth } from '../stores/auth';

const TRANSPORT_LABEL: Record<McpTransport, string> = {
  sse: 'SSE（HTTP）',
  streamable_http: 'Streamable HTTP',
};

const TRANSPORT_COLOR: Record<McpTransport, string> = {
  sse: 'cyan',
  streamable_http: 'purple',
};

// 卡片/抽屉标题的短标签：枚举原名 streamable_http 太长，挤占名称空间。
const TRANSPORT_SHORT: Record<McpTransport, string> = {
  sse: 'SSE',
  streamable_http: 'HTTP',
};

interface McpFormValues {
  name: string;
  transport: McpTransport;
  url?: string;
  headers?: string;
  enabled: boolean;
}

function parseJsonField(raw: string | undefined, label: string): Record<string, string> {
  if (!raw?.trim()) return {};
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    throw new Error(`${label} 不是合法 JSON`);
  }
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
    throw new Error(`${label} 必须是 JSON 对象`);
  }
  return parsed as Record<string, string>;
}

interface ParamRow {
  name: string;
  type: string;
  required: boolean;
  description: string;
}

function paramRows(tool: McpToolInfo): ParamRow[] {
  const schema = tool.input_schema ?? {};
  const required = new Set(schema.required ?? []);
  return Object.entries(schema.properties ?? {}).map(([name, prop]) => ({
    name,
    type: prop?.type ?? 'any',
    required: required.has(name),
    description: prop?.description ?? '',
  }));
}

const PARAM_COLUMNS = [
  {
    title: '参数',
    dataIndex: 'name',
    render: (v: string) => <span style={{ fontFamily: 'monospace', fontSize: 12 }}>{v}</span>,
  },
  {
    title: '类型',
    dataIndex: 'type',
    width: 90,
    render: (v: string) => <Tag style={{ fontFamily: 'monospace' }}>{v}</Tag>,
  },
  {
    title: '必填',
    dataIndex: 'required',
    width: 70,
    render: (v: boolean) => (v ? <Tag color="red">必填</Tag> : <Tag>可选</Tag>),
  },
  { title: '说明', dataIndex: 'description', ellipsis: true },
];

export default function McpPage() {
  const user = useAuth((s) => s.user);
  const demoMode = useAuth((s) => s.demoMode);
  const isAdmin = user?.role === 'admin';
  const [servers, setServers] = useState<McpServer[]>([]);
  const [loading, setLoading] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<McpServer | null>(null);
  const [saving, setSaving] = useState(false);
  const [modalTesting, setModalTesting] = useState(false);
  const [modalTest, setModalTest] = useState<McpTestResult | null>(null);
  // 实时探测结果（不落库）：卡片状态徽标 + 详情抽屉共用
  const [probes, setProbes] = useState<Record<number, McpToolsResult>>({});
  const [checking, setChecking] = useState<Record<number, boolean>>({});
  const [detailId, setDetailId] = useState<number | null>(null);
  const [form] = Form.useForm<McpFormValues>();

  const probe = useCallback(async (server: McpServer) => {
    setChecking((m) => ({ ...m, [server.id]: true }));
    try {
      const result = await api<McpToolsResult>(`/mcp-servers/${server.id}/tools`);
      setProbes((m) => ({ ...m, [server.id]: result }));
    } catch {
      setProbes((m) => ({
        ...m,
        [server.id]: { ok: false, detail: '状态探测请求失败', tools: [] },
      }));
    } finally {
      setChecking((m) => ({ ...m, [server.id]: false }));
    }
  }, []);

  const refresh = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      setServers(await api<McpServer[]>('/mcp-servers'));
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // 从列表派生，启用/删除后抽屉内容自动同步
  const detail = servers.find((s) => s.id === detailId) ?? null;

  const openCreate = () => {
    setEditing(null);
    setModalTest(null);
    form.resetFields();
    form.setFieldsValue({ transport: 'streamable_http', enabled: true });
    setModalOpen(true);
  };

  const openEdit = (server: McpServer) => {
    setEditing(server);
    setModalTest(null);
    const cfg = server.config_json;
    form.setFieldsValue({
      name: server.name,
      transport: server.transport,
      url: cfg.url,
      headers:
        cfg.headers && Object.keys(cfg.headers).length
          ? JSON.stringify(cfg.headers, null, 2)
          : undefined,
      enabled: server.enabled,
    });
    setModalOpen(true);
  };

  const draftConfig = async () => {
    const values = await form.validateFields(['transport', 'url', 'headers']);
    return {
      transport: values.transport,
      config_json: {
        url: values.url?.trim(),
        headers: parseJsonField(values.headers, 'Headers'),
      },
    };
  };

  const testDraft = async () => {
    let payload: Awaited<ReturnType<typeof draftConfig>>;
    try {
      payload = await draftConfig();
    } catch (err) {
      if (err instanceof Error) message.error(err.message);
      return; // 表单校验错误由 Form 自身展示
    }
    setModalTesting(true);
    setModalTest(null);
    try {
      setModalTest(
        await api<McpTestResult>('/mcp-servers/test-config', {
          method: 'POST',
          body: JSON.stringify(payload),
        }),
      );
    } catch (err) {
      message.error(err instanceof Error ? err.message : '测试失败');
    } finally {
      setModalTesting(false);
    }
  };

  const save = async () => {
    const values = await form.validateFields();
    let config: McpServer['config_json'];
    try {
      config = {
        url: values.url?.trim(),
        headers: parseJsonField(values.headers, 'Headers'),
      };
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
      // 配置可能已变，丢弃旧探测结果，下次点开详情重新检测
      if (editing) {
        setProbes((m) => {
          const next = { ...m };
          delete next[editing.id];
          return next;
        });
      }
      await refresh(true);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const toggle = async (server: McpServer, enabled: boolean) => {
    // 乐观更新：开关立即生效，失败时回滚
    setServers((list) => list.map((s) => (s.id === server.id ? { ...s, enabled } : s)));
    try {
      await api(`/mcp-servers/${server.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ enabled }),
      });
    } catch (err) {
      setServers((list) =>
        list.map((s) => (s.id === server.id ? { ...s, enabled: server.enabled } : s)),
      );
      message.error(err instanceof Error ? err.message : '操作失败');
    }
  };

  const remove = async (server: McpServer) => {
    try {
      await api(`/mcp-servers/${server.id}`, { method: 'DELETE' });
      message.success('已删除');
      setServers((list) => list.filter((s) => s.id !== server.id));
      setProbes((m) => {
        const next = { ...m };
        delete next[server.id];
        return next;
      });
    } catch (err) {
      message.error(err instanceof Error ? err.message : '删除失败');
    }
  };

  const statusBadge = (server: McpServer) => {
    if (!server.enabled) return <Badge status="default" text={<span style={{ fontSize: 12, color: '#9ca3af' }}>已禁用</span>} />;
    if (checking[server.id]) return <Badge status="processing" text={<span style={{ fontSize: 12, color: '#6b7280' }}>检测中</span>} />;
    const result = probes[server.id];
    if (!result) return <Badge status="default" text={<span style={{ fontSize: 12, color: '#9ca3af' }}>未检测</span>} />;
    if (result.ok)
      return (
        <Badge
          status="success"
          text={<span style={{ fontSize: 12, color: '#6b7280' }}>在线 · {result.tools.length} 个工具</span>}
        />
      );
    return <Badge status="error" text={<span style={{ fontSize: 12, color: '#6b7280' }}>离线</span>} />;
  };

  const detailProbe = detail ? probes[detail.id] : undefined;
  const detailChecking = detail ? checking[detail.id] : false;

  return (
    <div>
      <Flex justify="space-between" align="center" style={{ marginBottom: 16 }}>
        <div>
          <Typography.Title level={4} style={{ margin: 0 }}>
            已安装 MCP
          </Typography.Title>
          <Typography.Text type="secondary" style={{ fontSize: 13 }}>
            启用的 MCP 服务工具会注入所有对话；连接失败不影响正常聊天。点击卡片查看工具列表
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
              <Card
                hoverable
                loading={loading}
                style={{ height: '100%' }}
                styles={{ body: { padding: 16 } }}
                onClick={() => {
                  setDetailId(server.id);
                  // 懒探测：点开详情才连接检测，结果缓存回卡片徽标
                  void probe(server);
                }}
              >
                <Flex align="center" gap={8}>
                  <ApiOutlined style={{ color: '#4f46e5', fontSize: 16 }} />
                  <span style={{ fontWeight: 600 }}>{server.name}</span>
                  <Tag color={TRANSPORT_COLOR[server.transport]}>{TRANSPORT_SHORT[server.transport]}</Tag>
                </Flex>
                <Tooltip title={server.config_json.url}>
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
                    {server.config_json.url || '（无地址）'}
                  </p>
                </Tooltip>
                <Flex justify="space-between" align="center">
                  {statusBadge(server)}
                  {isAdmin && (
                    <Flex
                      align="center"
                      gap={6}
                      onClick={(e) => e.stopPropagation()}
                    >
                      <Tooltip title={demoMode ? '演示模式下不可修改' : server.enabled ? '禁用' : '启用'}>
                        <Switch
                          size="small"
                          checked={server.enabled}
                          disabled={demoMode}
                          onChange={(checked) => void toggle(server, checked)}
                        />
                      </Tooltip>
                      <Tooltip title={demoMode ? '演示模式下不可修改' : ''}>
                        <span>
                          <Button size="small" type="text" icon={<EditOutlined />} disabled={demoMode} onClick={() => openEdit(server)} />
                        </span>
                      </Tooltip>
                      <Tooltip title={demoMode ? '演示模式下不可删除' : ''}>
                        <Popconfirm title="删除该 MCP 服务？" disabled={demoMode} onConfirm={() => void remove(server)}>
                          <span>
                            <Button size="small" type="text" danger icon={<DeleteOutlined />} disabled={demoMode} />
                          </span>
                        </Popconfirm>
                      </Tooltip>
                    </Flex>
                  )}
                </Flex>
              </Card>
            </Col>
          ))}
        </Row>
      )}

      <Drawer
        title={
          detail && (
            <Flex align="center" gap={8}>
              <ApiOutlined style={{ color: '#4f46e5' }} />
              <span>{detail.name}</span>
              <Tag color={TRANSPORT_COLOR[detail.transport]}>{TRANSPORT_SHORT[detail.transport]}</Tag>
            </Flex>
          )
        }
        width={620}
        open={!!detail}
        onClose={() => setDetailId(null)}
        extra={
          detail && (
            <Button
              size="small"
              icon={<ReloadOutlined />}
              loading={detailChecking}
              onClick={() => void probe(detail)}
            >
              重新检测
            </Button>
          )
        }
      >
        {detail && (
          <>
            <Descriptions
              size="small"
              column={1}
              bordered
              items={[
                {
                  key: 'url',
                  label: '服务地址',
                  children: (
                    <Typography.Text style={{ fontFamily: 'monospace', fontSize: 12 }} copyable>
                      {detail.config_json.url || '（无地址）'}
                    </Typography.Text>
                  ),
                },
                {
                  key: 'transport',
                  label: '协议',
                  children: TRANSPORT_LABEL[detail.transport] ?? detail.transport,
                },
                {
                  key: 'status',
                  label: '状态',
                  children: statusBadge(detail),
                },
                {
                  key: 'updated',
                  label: '更新时间',
                  children: dayjs(detail.updated_at).format('YYYY-MM-DD HH:mm'),
                },
              ]}
            />

            <Typography.Title level={5} style={{ marginTop: 20 }}>
              工具列表
              {detailProbe?.ok ? `（${detailProbe.tools.length}）` : ''}
            </Typography.Title>

            {detailChecking && !detailProbe ? (
              <Flex vertical align="center" gap={12} style={{ padding: 32 }}>
                <Spin />
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  正在连接服务获取工具…
                </Typography.Text>
              </Flex>
            ) : detailProbe && !detailProbe.ok ? (
              <Alert
                type="error"
                showIcon
                message="连接失败，无法获取工具列表"
                description={detailProbe.detail}
              />
            ) : detailProbe && detailProbe.tools.length === 0 ? (
              <Empty description="该服务未提供任何工具" />
            ) : detailProbe ? (
              <Collapse
                items={detailProbe.tools.map((tool) => {
                  const rows = paramRows(tool);
                  return {
                    key: tool.name,
                    label: (
                      <div>
                        <Flex align="center" gap={8}>
                          <ToolOutlined style={{ color: '#4f46e5' }} />
                          <span style={{ fontFamily: 'monospace', fontWeight: 600 }}>
                            {tool.name}
                          </span>
                          {rows.length > 0 && (
                            <Tag style={{ fontSize: 11 }}>{rows.length} 个参数</Tag>
                          )}
                        </Flex>
                        {tool.description && (
                          <Typography.Paragraph
                            type="secondary"
                            style={{ fontSize: 12, margin: '4px 0 0 22px' }}
                            ellipsis={{ rows: 2 }}
                          >
                            {tool.description}
                          </Typography.Paragraph>
                        )}
                      </div>
                    ),
                    children: (
                      <>
                        <Typography.Paragraph style={{ fontSize: 13, whiteSpace: 'pre-wrap' }}>
                          {tool.description || '（无描述）'}
                        </Typography.Paragraph>
                        {rows.length > 0 ? (
                          <Table<ParamRow>
                            size="small"
                            rowKey="name"
                            columns={PARAM_COLUMNS}
                            dataSource={rows}
                            pagination={false}
                          />
                        ) : (
                          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                            该工具无参数
                          </Typography.Text>
                        )}
                      </>
                    ),
                  };
                })}
              />
            ) : null}
          </>
        )}
      </Drawer>

      <Modal
        title={editing ? '编辑 MCP 服务' : '添加 MCP 服务'}
        open={modalOpen}
        onCancel={() => setModalOpen(false)}
        width={560}
        destroyOnClose
        footer={
          <Flex justify="space-between" align="center">
            <Button
              icon={<ExperimentOutlined />}
              loading={modalTesting}
              onClick={() => void testDraft()}
            >
              测试连接
            </Button>
            <Space>
              <Button onClick={() => setModalOpen(false)}>取消</Button>
              <Button type="primary" loading={saving} onClick={() => void save()}>
                {editing ? '保存' : '添加'}
              </Button>
            </Space>
          </Flex>
        }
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
          <Form.Item name="enabled" label="启用" valuePropName="checked" style={{ marginBottom: modalTest ? 12 : undefined }}>
            <Switch />
          </Form.Item>
          {modalTest && (
            <Alert
              type={modalTest.ok ? 'success' : 'error'}
              showIcon
              message={modalTest.ok ? '连接成功' : '连接失败'}
              description={
                <div style={{ fontSize: 12 }}>
                  <div>{modalTest.detail}</div>
                  {modalTest.tools.length > 0 && (
                    <div style={{ color: '#6b7280', marginTop: 4 }}>
                      工具：{modalTest.tools.join('、')}
                    </div>
                  )}
                </div>
              }
            />
          )}
        </Form>
      </Modal>
    </div>
  );
}