// Model config management: table + CRUD actions, backed by the shared form
// modal. Admins write; everyone reads.

import {
  DeleteOutlined,
  EditOutlined,
  ExperimentOutlined,
  PlusOutlined,
  StarFilled,
  StarOutlined,
} from '@ant-design/icons';
import {
  Button,
  Flex,
  Form,
  Popconfirm,
  Space,
  Table,
  Tag,
  Tooltip,
  Typography,
  message,
  notification,
} from 'antd';
import { useCallback, useEffect, useState } from 'react';
import { api } from '../../api/client';
import type {
  LocalModelInfo,
  ModelConfig,
  ModelProvider,
  ModelTestResult,
} from '../../api/types';
import { useAuth } from '../../stores/auth';
import { useChat } from '../../stores/chat';
import ModelConfigFormModal from './ModelConfigFormModal';
import {
  DEFAULT_MAX_INPUT,
  DEFAULT_MAX_OUTPUT,
  KIND_COLOR,
  KIND_LABEL,
  formatTokens,
  type ConfigFormValues,
} from './modelConfigShared';

export default function ModelConfigTab() {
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
        thinking:
          values.kind === 'chat' &&
          providers.find((p) => p.id === values.provider)?.thinking_supported
            ? values.thinking
            : 'default',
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
      <ModelConfigFormModal
        form={form}
        open={modalOpen}
        editing={editing}
        configs={configs}
        providers={providers}
        localModels={localModels}
        saving={saving}
        onCancel={() => setModalOpen(false)}
        onOk={() => void save()}
      />
    </>
  );
}
