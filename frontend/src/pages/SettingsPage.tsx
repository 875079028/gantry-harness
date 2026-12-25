import {
  DeleteOutlined,
  EditOutlined,
  ExperimentOutlined,
  PlusOutlined,
  StarFilled,
  StarOutlined,
} from '@ant-design/icons';
import {
  Alert,
  Button,
  Card,
  Flex,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Radio,
  Select,
  Space,
  Spin,
  Switch,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
  message,
  notification,
} from 'antd';
import { useCallback, useEffect, useState } from 'react';
import { api } from '../api/client';
import type {
  LocalModelInfo,
  ModelConfig,
  ModelProvider,
  ModelTestResult,
  SecuritySettings,
  SystemSettings,
} from '../api/types';
import { useAuth } from '../stores/auth';
import { useChat } from '../stores/chat';

const DEFAULT_MAX_INPUT = 1_000_000;
const DEFAULT_MAX_OUTPUT = 128_000;
// image 为预留类型：仅配置存储，生成功能尚未开放。
const KIND_LABEL: Record<string, string> = {
  chat: '对话',
  embedding: 'Embedding',
  image: '图像生成',
};
const KIND_COLOR: Record<string, string> = {
  chat: 'blue',
  embedding: 'cyan',
  image: 'magenta',
};
const CONTEXT_PRESETS = [8_000, 32_000, 64_000, 128_000, 200_000, 1_000_000];
const OUTPUT_PRESETS = [4_000, 8_000, 16_000, 32_000, 64_000, 128_000];

function formatTokens(v: number): string {
  if (v >= 1_000_000) return `${parseFloat((v / 1_000_000).toFixed(2))}M`;
  if (v >= 1_000) return `${parseFloat((v / 1_000).toFixed(1))}K`;
  return String(v);
}

function TokenPresets({
  presets,
  value,
  onPick,
}: {
  presets: number[];
  value?: number;
  onPick: (v: number) => void;
}) {
  return (
    <Flex align="center" wrap gap={4} style={{ marginTop: 6 }}>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        快速填写
      </Typography.Text>
      {presets.map((p) => (
        <Tag.CheckableTag key={p} checked={value === p} onChange={() => onPick(p)}>
          {formatTokens(p)}
        </Tag.CheckableTag>
      ))}
    </Flex>
  );
}

interface ConfigFormValues {
  kind: 'chat' | 'embedding' | 'image';
  name: string;
  base_url: string;
  api_key?: string;
  model_name: string;
  embed_dim?: number;
  params_json?: string;
  provider: string;
  input_modalities: ('text' | 'image')[];
  max_input_tokens?: number;
  max_output_tokens?: number;
  thinking: 'default' | 'on' | 'off';
  is_default: boolean;
}

function ModelConfigTab() {
  const user = useAuth((s) => s.user);
  const loadModels = useChat((s) => s.loadModels);
  const isAdmin = user?.role === 'admin';
  const [configs, setConfigs] = useState<ModelConfig[]>([]);
  const [providers, setProviders] = useState<ModelProvider[]>([]);
  const [localModels, setLocalModels] = useState<LocalModelInfo[]>([]);
  const [loading, setLoading] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ModelConfig | null>(null);
  const [saving, setSaving] = useState(false);
  const [testingId, setTestingId] = useState<number | null>(null);
  const [form] = Form.useForm<ConfigFormValues>();
  const kind = Form.useWatch('kind', form);
  const provider = Form.useWatch('provider', form);
  const maxInput = Form.useWatch('max_input_tokens', form);
  const maxOutput = Form.useWatch('max_output_tokens', form);
  const thinkingSupported = providers.find((p) => p.id === provider)?.thinking_supported ?? false;
  // 本地 ONNX：仅 embedding 类型可选，模型文件内置于 backend/models/。
  const isLocal = kind === 'embedding' && provider === 'local';

  const refresh = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      setConfigs(await api<ModelConfig[]>('/model-configs'));
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
    api<ModelProvider[]>('/model-configs/providers').then(setProviders).catch(() => undefined);
    api<LocalModelInfo[]>('/model-configs/local-models').then(setLocalModels).catch(() => undefined);
  }, [refresh]);

  const openCreate = () => {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({
      kind: 'chat',
      // 该类型首个模型自动设为默认，保证每种类型至少有一个默认模型。
      is_default: !configs.some((c) => c.kind === 'chat'),
      provider: 'other',
      input_modalities: ['text', 'image'],
      max_input_tokens: DEFAULT_MAX_INPUT,
      max_output_tokens: DEFAULT_MAX_OUTPUT,
      thinking: 'default',
    });
    setModalOpen(true);
  };

  const openEdit = (record: ModelConfig) => {
    setEditing(record);
    form.setFieldsValue({
      kind: record.kind,
      name: record.name,
      base_url: record.base_url,
      api_key: undefined,
      model_name: record.model_name,
      embed_dim: record.embed_dim ?? undefined,
      params_json: Object.keys(record.params_json).length
        ? JSON.stringify(record.params_json, null, 2)
        : undefined,
      provider: record.provider ?? 'other',
      input_modalities: record.input_modalities ?? ['text', 'image'],
      max_input_tokens: record.max_input_tokens ?? DEFAULT_MAX_INPUT,
      max_output_tokens: record.max_output_tokens ?? DEFAULT_MAX_OUTPUT,
      thinking: record.thinking ?? 'default',
      is_default: record.is_default,
    });
    setModalOpen(true);
  };

  const save = async () => {
    const values = await form.validateFields();
    // 每种类型（对话 / Embedding）至少保留一个默认模型：关闭「设为默认」前，
    // 同类型必须已有其他默认模型，否则新建会话将无模型可用。
    const kindHasDefault = configs.some(
      (c) => c.kind === values.kind && c.id !== editing?.id && c.is_default,
    );
    if (!values.is_default && !kindHasDefault) {
      message.error('至少需要保留一个默认模型，请勾选「设为默认」或先将其他模型设为默认');
      return;
    }
    let params: Record<string, unknown> = {};
    if (values.params_json?.trim()) {
      try {
        params = JSON.parse(values.params_json);
      } catch {
        message.error('模型参数不是合法 JSON');
        return;
      }
    }
    setSaving(true);
    try {
      const payload = {
        kind: values.kind,
        name: values.name,
        base_url: values.provider === 'local' ? 'local' : values.base_url,
        model_name: values.model_name,
        params_json: params,
        embed_dim: values.kind === 'embedding' ? values.embed_dim : null,
        provider: values.provider,
        input_modalities: values.kind === 'chat' ? values.input_modalities : null,
        max_input_tokens: values.kind === 'chat' ? (values.max_input_tokens ?? null) : null,
        max_output_tokens: values.kind === 'chat' ? (values.max_output_tokens ?? null) : null,
        thinking: values.kind === 'chat' && thinkingSupported ? values.thinking : 'default',
        is_default: values.is_default,
        ...(values.api_key
          ? { api_key: values.api_key }
          : !editing && values.provider === 'local'
            ? { api_key: 'local' }
            : {}),
      };
      if (editing) {
        await api(`/model-configs/${editing.id}`, {
          method: 'PATCH',
          body: JSON.stringify(payload),
        });
      } else {
        if (!values.api_key) {
          message.error('请填写 API Key');
          return;
        }
        await api('/model-configs', { method: 'POST', body: JSON.stringify(payload) });
      }
      message.success(editing ? '已保存' : '已添加');
      setModalOpen(false);
      await refresh(true);
      await loadModels();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const runTest = async (record: ModelConfig) => {
    setTestingId(record.id);
    try {
      const result = await api<ModelTestResult>(`/model-configs/${record.id}/test`, {
        method: 'POST',
      });
      notification[result.ok ? 'success' : 'error']({
        message: result.ok ? `${record.name} 连通正常` : `${record.name} 连通失败`,
        description: (
          <div style={{ fontSize: 12 }}>
            <div>耗时 {result.latency_ms} ms</div>
            {result.embed_dim && <div>向量维度 {result.embed_dim}</div>}
            <div style={{ color: '#9ca3af', wordBreak: 'break-all' }}>{result.detail}</div>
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

  const setDefault = async (record: ModelConfig) => {
    try {
      await api(`/model-configs/${record.id}/default`, { method: 'POST' });
      message.success(`已将 ${record.name} 设为默认${KIND_LABEL[record.kind] ?? record.kind}模型`);
      // 本地同步默认标记（同类型仅保留一个默认），避免整表刷新闪烁
      setConfigs((list) =>
        list.map((c) => ({
          ...c,
          is_default: c.id === record.id ? true : c.kind === record.kind ? false : c.is_default,
        })),
      );
      await loadModels();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '设置失败');
    }
  };

  const remove = async (record: ModelConfig) => {
    try {
      await api(`/model-configs/${record.id}`, { method: 'DELETE' });
      message.success('已删除');
      setConfigs((list) => list.filter((c) => c.id !== record.id));
      await loadModels();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '删除失败');
    }
  };

  return (
    <>
      <Flex justify="space-between" style={{ marginBottom: 16 }}>
        <Typography.Text type="secondary" style={{ fontSize: 13 }}>
          对话模型用于聊天；Embedding 模型用于知识库检索；图像生成模型为预留类型。API Key 加密存储。
        </Typography.Text>
        {isAdmin && (
          <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
            添加模型
          </Button>
        )}
      </Flex>
      <Table<ModelConfig>
        rowKey="id"
        loading={loading}
        dataSource={configs}
        pagination={false}
        // 窗口变窄时横向滚动，避免列被挤压导致文字竖排
        scroll={{ x: 'max-content' }}
        columns={[
          {
            title: '名称',
            dataIndex: 'name',
            width: 200,
            render: (name: string, record) => (
              <Space>
                <span style={{ fontWeight: 500 }}>{name}</span>
                {record.is_default && <Tag color="purple">默认</Tag>}
              </Space>
            ),
          },
          {
            title: '类型',
            dataIndex: 'kind',
            width: 110,
            render: (kind: string) => (
              <Tag color={KIND_COLOR[kind] ?? 'default'}>{KIND_LABEL[kind] ?? kind}</Tag>
            ),
          },
          {
            title: '模型',
            dataIndex: 'model_name',
            width: 180,
            ellipsis: true,
            render: (v: string) => <code>{v}</code>,
          },
          { title: 'Base URL', dataIndex: 'base_url', width: 260, ellipsis: true },
          { title: 'API Key', dataIndex: 'api_key_masked', width: 120 },
          {
            title: '上下文',
            dataIndex: 'max_input_tokens',
            width: 80,
            render: (v: number | null) => (v ? formatTokens(v) : '-'),
          },
          {
            title: '维度',
            dataIndex: 'embed_dim',
            width: 80,
            render: (v: number | null) => v ?? '-',
          },
          {
            title: '操作',
            width: isAdmin ? 200 : 60,
            render: (_, record) => (
              <Space size={4}>
                <Tooltip title={record.kind === 'image' ? '预留类型，暂不支持测试' : '连通性测试'}>
                  <Button
                    size="small"
                    type="text"
                    icon={<ExperimentOutlined />}
                    loading={testingId === record.id}
                    disabled={record.kind === 'image'}
                    onClick={() => void runTest(record)}
                  />
                </Tooltip>
                {isAdmin && (
                  <>
                    <Tooltip title={record.is_default ? '已是默认' : '设为默认'}>
                      <Button
                        size="small"
                        type="text"
                        icon={
                          record.is_default ? (
                            <StarFilled style={{ color: '#f59e0b' }} />
                          ) : (
                            <StarOutlined />
                          )
                        }
                        onClick={() => void setDefault(record)}
                      />
                    </Tooltip>
                    <Tooltip title="编辑">
                      <Button
                        size="small"
                        type="text"
                        icon={<EditOutlined />}
                        onClick={() => openEdit(record)}
                      />
                    </Tooltip>
                    {!record.is_default && (
                      <Popconfirm title="删除该模型配置？" onConfirm={() => void remove(record)}>
                        <Tooltip title="删除">
                          <Button size="small" type="text" danger icon={<DeleteOutlined />} />
                        </Tooltip>
                      </Popconfirm>
                    )}
                  </>
                )}
              </Space>
            ),
          },
        ]}
      />
      <Modal
        title={editing ? '编辑模型' : '添加模型'}
        open={modalOpen}
        onCancel={() => setModalOpen(false)}
        onOk={() => void save()}
        confirmLoading={saving}
        width={640}
        centered
        destroyOnClose
        styles={{ body: { maxHeight: 'calc(100vh - 260px)', overflowY: 'auto', paddingRight: 4 } }}
      >
        <Form form={form} layout="vertical" className="compact-form" style={{ marginTop: 12 }}>
          <Flex gap={16}>
            <Form.Item name="kind" label="类型" rules={[{ required: true }]} style={{ width: 160 }}>
              <Select
                disabled={!!editing}
                options={[
                  { value: 'chat', label: '对话模型' },
                  { value: 'embedding', label: 'Embedding 模型' },
                  { value: 'image', label: '图像生成模型' },
                ]}
                onChange={(k: 'chat' | 'embedding' | 'image') =>
                  // 切换类型时重算默认：新类型尚无默认模型则自动勾选。
                  form.setFieldValue(
                    'is_default',
                    !configs.some((c) => c.kind === k && c.is_default),
                  )
                }
              />
            </Form.Item>
            <Form.Item name="name" label="显示名称" rules={[{ required: true, message: '请输入名称' }]} style={{ flex: 1 }}>
              <Input placeholder="如：DeepSeek-V3" />
            </Form.Item>
          </Flex>
          {kind === 'embedding' && (
            <Form.Item
              name="provider"
              label="运行方式"
              rules={[{ required: true }]}
              extra="本地 ONNX 在服务器进程内推理，无需外部 API"
            >
              <Select
                options={providers.map((p) => ({ value: p.id, label: p.label }))}
                onChange={(id) => {
                  if (id === 'local' && localModels[0]) {
                    form.setFieldValue('model_name', localModels[0].id);
                    form.setFieldValue('embed_dim', localModels[0].dim);
                  }
                }}
              />
            </Form.Item>
          )}
          {!isLocal && (
            <Form.Item name="base_url" label="Base URL" rules={[{ required: true, message: '请输入 Base URL' }]}>
              <Input placeholder="https://api.deepseek.com/v1" />
            </Form.Item>
          )}
          <Flex gap={16}>
            {!isLocal && (
              <Form.Item
                name="api_key"
                label="API Key"
                style={{ flex: 1 }}
                rules={editing ? [] : [{ required: true, message: '请输入 API Key' }]}
              >
                <Input.Password
                  placeholder={editing ? '留空保持不变' : 'sk-...'}
                  autoComplete="new-password"
                />
              </Form.Item>
            )}
            <Form.Item
              name="model_name"
              label={isLocal ? '本地模型' : '模型名'}
              rules={[{ required: true, message: isLocal ? '请选择本地模型' : '请输入模型名' }]}
              style={{ flex: 1 }}
            >
              {isLocal ? (
                <Select
                  options={localModels.map((m) => ({ value: m.id, label: m.label }))}
                  onChange={(id) =>
                    form.setFieldValue(
                      'embed_dim',
                      localModels.find((m) => m.id === id)?.dim,
                    )
                  }
                />
              ) : (
                <Input placeholder="deepseek-chat / text-embedding-v3" />
              )}
            </Form.Item>
          </Flex>
          {kind === 'chat' && (
            <>
              <Flex gap={16}>
                <Form.Item
                  name="provider"
                  label="模型提供商"
                  rules={[{ required: true }]}
                  style={{ flex: 1 }}
                  extra="厂商参数由平台自动注入"
                >
                  <Select
                    options={providers
                      .filter((p) => p.id !== 'local')
                      .map((p) => ({ value: p.id, label: p.label }))}
                    onChange={(id) => {
                      const supported = providers.find((p) => p.id === id)?.thinking_supported;
                      if (!supported) form.setFieldValue('thinking', 'default');
                    }}
                  />
                </Form.Item>
                <Form.Item
                  name="thinking"
                  label="思考模式"
                  style={{ flex: 1 }}
                  extra={
                    thinkingSupported
                      ? '自动：跟随模型默认'
                      : '无请求级开关（如 DeepSeek 用 reasoner 模型名）'
                  }
                >
                  <Select
                    disabled={!thinkingSupported}
                    options={[
                      { value: 'default', label: '自动' },
                      { value: 'on', label: '开启' },
                      { value: 'off', label: '关闭' },
                    ]}
                  />
                </Form.Item>
              </Flex>
              <Form.Item
                name="input_modalities"
                label="支持的输入类型"
                rules={[{ required: true, message: '至少选择一种输入类型' }]}
              >
                <Select
                  mode="multiple"
                  options={[
                    { value: 'text', label: '文本' },
                    { value: 'image', label: '图像' },
                  ]}
                />
              </Form.Item>
              <Flex gap={16}>
                <Form.Item
                  name="max_input_tokens"
                  label="上下文窗口（Token 数）"
                  style={{ flex: 1, marginBottom: 0 }}
                >
                  <InputNumber<number>
                    min={1}
                    style={{ width: '100%' }}
                    placeholder={`如 ${DEFAULT_MAX_INPUT.toLocaleString()}`}
                    formatter={(v) => `${v}`.replace(/\B(?=(\d{3})+(?!\d))/g, ',')}
                    parser={(v) => Number((v ?? '').replace(/,/g, ''))}
                  />
                </Form.Item>
                <Form.Item
                  name="max_output_tokens"
                  label="最大输出 Token"
                  style={{ flex: 1, marginBottom: 0 }}
                >
                  <InputNumber<number>
                    min={1}
                    style={{ width: '100%' }}
                    placeholder={`如 ${DEFAULT_MAX_OUTPUT.toLocaleString()}`}
                    formatter={(v) => `${v}`.replace(/\B(?=(\d{3})+(?!\d))/g, ',')}
                    parser={(v) => Number((v ?? '').replace(/,/g, ''))}
                  />
                </Form.Item>
              </Flex>
              <Flex gap={16} style={{ marginBottom: 14 }}>
                <div style={{ flex: 1 }}>
                  <TokenPresets
                    presets={CONTEXT_PRESETS}
                    value={maxInput}
                    onPick={(v) => form.setFieldValue('max_input_tokens', v)}
                  />
                </div>
                <div style={{ flex: 1 }}>
                  <TokenPresets
                    presets={OUTPUT_PRESETS}
                    value={maxOutput}
                    onPick={(v) => form.setFieldValue('max_output_tokens', v)}
                  />
                </div>
              </Flex>
            </>
          )}
          {kind === 'image' && (
            <Alert
              type="info"
              showIcon
              style={{ marginBottom: 14 }}
              message="图像生成模型为预留类型"
              description="当前仅保存配置（名称 / Base URL / Key / 模型名），生成功能尚未开放。"
            />
          )}
          {kind === 'embedding' && (
            <Form.Item
              name="embed_dim"
              label="向量维度"
              rules={[{ required: true, message: 'Embedding 模型必须填写维度' }]}
              extra={
                isLocal
                  ? '由所选本地模型决定，不可修改'
                  : '更换不同维度的 Embedding 模型后，知识库需要重建索引'
              }
            >
              <InputNumber min={1} style={{ width: '100%' }} placeholder="如 1024 / 1536" disabled={isLocal} />
            </Form.Item>
          )}
          {isLocal && (
            <Alert
              type="info"
              showIcon
              style={{ marginBottom: 14 }}
              message="本地模型文件需内置于项目"
              description="backend/models/<模型目录>/ 下放置 model.onnx 与 tokenizer.json；缺失时索引与检索会报错提示。"
            />
          )}
          <Form.Item name="params_json" label="高级参数（JSON，可选，优先于自动注入）">
            <Input.TextArea rows={2} placeholder='{"temperature": 0.7}' style={{ fontFamily: 'monospace' }} />
          </Form.Item>
          <Form.Item name="is_default" label="设为默认" valuePropName="checked" style={{ marginBottom: 0 }}>
            <Switch />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}

function SystemTab() {
  const demoMode = useAuth((s) => s.demoMode);
  const [settings, setSettings] = useState<SystemSettings | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api<SystemSettings>('/settings/public').then(setSettings).catch(() => undefined);
  }, []);

  const toggleRegistration = async (open: boolean) => {
    setSaving(true);
    try {
      setSettings(await api<SystemSettings>('/settings', {
        method: 'PUT',
        body: JSON.stringify({ registration_open: open }),
      }));
      message.success(open ? '已开放注册' : '已关闭注册');
    } catch (err) {
      message.error(err instanceof Error ? err.message : '保存失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card style={{ maxWidth: 560 }}>
      {demoMode && (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 16 }}
          message="当前为演示模式：管理员密码不可修改、沙箱不可关闭、注册不可开启。演示模式由服务端配置控制，页面不可切换。"
        />
      )}
      <Flex justify="space-between" align="center">
        <div>
          <div style={{ fontWeight: 500 }}>开放注册</div>
          <div style={{ color: '#9ca3af', fontSize: 12 }}>关闭后，登录页不再允许新用户注册</div>
        </div>
        <Tooltip title={demoMode ? '演示模式下不可开启' : ''}>
          <span>
            <Switch
              checked={settings?.registration_open ?? !demoMode}
              loading={saving || settings === null}
              disabled={demoMode}
              onChange={toggleRegistration}
            />
          </span>
        </Tooltip>
      </Flex>
    </Card>
  );
}

function SecurityTab() {
  const demoMode = useAuth((s) => s.demoMode);
  const [settings, setSettings] = useState<SecuritySettings | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api<SecuritySettings>('/settings/security').then(setSettings).catch(() => undefined);
  }, []);

  if (!settings) {
    return (
      <div style={{ padding: 40, textAlign: 'center' }}>
        <Spin />
      </div>
    );
  }

  const patch = (p: Partial<SecuritySettings>) => setSettings({ ...settings, ...p });

  const patchRule = (idx: number, p: Partial<SecuritySettings['execute_rules'][number]>) =>
    patch({
      execute_rules: settings.execute_rules.map((r, i) => (i === idx ? { ...r, ...p } : r)),
    });

  const save = async () => {
    if (settings.execute_policy === 'rules') {
      if (settings.execute_rules.some((r) => !r.pattern.trim())) {
        message.error('存在空的命令匹配规则，请填写或删除');
        return;
      }
    }
    setSaving(true);
    try {
      setSettings(
        await api<SecuritySettings>('/settings/security', {
          method: 'PUT',
          body: JSON.stringify(settings),
        }),
      );
      message.success('已保存，下一轮回答生效');
    } catch (err) {
      message.error(err instanceof Error ? err.message : '保存失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div style={{ maxWidth: 640 }}>
      <Typography.Text type="secondary" style={{ fontSize: 13, display: 'block', marginBottom: 16 }}>
        控制「按安全设置」模式下哪些操作需要审批。上传目录与技能目录始终只读；会话中选择「允许所有权限」将跳过此处所有审批。
      </Typography.Text>
      <Card title="命令执行审批" size="small" style={{ marginBottom: 16 }}>
        <Radio.Group
          value={settings.execute_policy}
          onChange={(e) => patch({ execute_policy: e.target.value })}
          options={[
            { value: 'always_ask', label: '每次询问' },
            { value: 'rules', label: '按规则' },
            { value: 'never_ask', label: '不询问' },
          ]}
        />
        {settings.execute_policy === 'rules' && (
          <div style={{ marginTop: 12 }}>
            <div style={{ color: '#9ca3af', fontSize: 12, marginBottom: 8 }}>
              通配符匹配完整命令（如 rm *、git push*），按顺序首条命中生效；未命中的命令自动允许。
            </div>
            {settings.execute_rules.map((rule, idx) => (
              <Flex key={idx} gap={8} style={{ marginBottom: 8 }}>
                <Input
                  style={{ flex: 1, fontFamily: 'monospace' }}
                  placeholder="rm *"
                  value={rule.pattern}
                  onChange={(e) => patchRule(idx, { pattern: e.target.value })}
                />
                <Select
                  style={{ width: 120 }}
                  value={rule.action}
                  onChange={(action) => patchRule(idx, { action })}
                  options={[
                    { value: 'ask', label: '需要审批' },
                    { value: 'allow', label: '自动允许' },
                  ]}
                />
                <Button
                  danger
                  icon={<DeleteOutlined />}
                  onClick={() =>
                    patch({ execute_rules: settings.execute_rules.filter((_, i) => i !== idx) })
                  }
                />
              </Flex>
            ))}
            <Button
              size="small"
              icon={<PlusOutlined />}
              onClick={() =>
                patch({ execute_rules: [...settings.execute_rules, { pattern: '', action: 'ask' }] })
              }
            >
              添加规则
            </Button>
            {!settings.execute_rules.some((r) => r.action === 'ask') && (
              <div style={{ color: '#f59e0b', fontSize: 12, marginTop: 8 }}>
                没有「需要审批」的规则，所有 shell 命令将直接执行。
              </div>
            )}
          </div>
        )}
        {settings.execute_policy === 'never_ask' && (
          <div style={{ color: '#f59e0b', fontSize: 12, marginTop: 8 }}>
            所有 shell 命令将直接执行，请确认信任当前使用场景。
          </div>
        )}
      </Card>
      <Card title="文件与记忆审批" size="small" style={{ marginBottom: 16 }}>
        <Flex justify="space-between" align="center">
          <div>
            <div style={{ fontWeight: 500 }}>删除文件需要审批</div>
            <div style={{ color: '#9ca3af', fontSize: 12 }}>助手删除工作区文件前暂停等待批准</div>
          </div>
          <Switch
            checked={settings.delete_approval}
            onChange={(v) => patch({ delete_approval: v })}
          />
        </Flex>
        <Flex justify="space-between" align="center" style={{ marginTop: 16 }}>
          <div>
            <div style={{ fontWeight: 500 }}>写入长期记忆需要审批</div>
            <div style={{ color: '#9ca3af', fontSize: 12 }}>助手修改跨会话记忆（/memories/）前暂停等待批准</div>
          </div>
          <Switch
            checked={settings.memory_write_approval}
            onChange={(v) => patch({ memory_write_approval: v })}
          />
        </Flex>
        <Flex justify="space-between" align="center" style={{ marginTop: 16 }}>
          <div>
            <div style={{ fontWeight: 500 }}>定时任务变更需要审批</div>
            <div style={{ color: '#9ca3af', fontSize: 12 }}>助手创建、修改或删除定时任务前暂停等待批准</div>
          </div>
          <Switch
            checked={settings.schedule_approval}
            onChange={(v) => patch({ schedule_approval: v })}
          />
        </Flex>
      </Card>
      <Card title="沙箱隔离" size="small" style={{ marginBottom: 16 }}>
        <Flex justify="space-between" align="center">
          <div>
            <div style={{ fontWeight: 500 }}>在隔离沙箱内执行命令</div>
            <div style={{ color: '#9ca3af', fontSize: 12 }}>
              每个用户独立沙箱，shell 命令与宿主机隔离；沙箱不可用时自动回退本机执行
            </div>
          </div>
          <Tooltip title={demoMode ? '演示模式下不可关闭' : ''}>
            <span>
              <Switch
                checked={settings.sandbox_enabled}
                disabled={demoMode}
                onChange={(v) => patch({ sandbox_enabled: v })}
              />
            </span>
          </Tooltip>
        </Flex>
        <Flex justify="space-between" align="center" style={{ marginTop: 16 }}>
          <div>
            <div style={{ fontWeight: 500 }}>允许沙箱访问网络</div>
            <div style={{ color: '#9ca3af', fontSize: 12 }}>
              技能安装依赖（如 npm install）需要网络；关闭后沙箱完全断网
            </div>
          </div>
          <Switch
            checked={settings.sandbox_network}
            disabled={!settings.sandbox_enabled}
            onChange={(v) => patch({ sandbox_network: v })}
          />
        </Flex>
      </Card>
      <Button type="primary" loading={saving} onClick={() => void save()}>
        保存安全设置
      </Button>
    </div>
  );
}

export default function SettingsPage() {
  const user = useAuth((s) => s.user);
  const items = [
    { key: 'models', label: '模型配置', children: <ModelConfigTab /> },
    ...(user?.role === 'admin'
      ? [
          { key: 'security', label: '安全设置', children: <SecurityTab /> },
          { key: 'system', label: '系统设置', children: <SystemTab /> },
        ]
      : []),
  ];
  return (
    <Card>
      <Tabs items={items} />
    </Card>
  );
}