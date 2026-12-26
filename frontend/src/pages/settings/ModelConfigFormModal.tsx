// Create / edit dialog for a model config. The form instance is owned by the
// tab so it can be pre-filled before the modal opens.

import { Alert, Flex, Form, Input, InputNumber, Modal, Select, Switch } from 'antd';
import type { FormInstance } from 'antd';
import type { LocalModelInfo, ModelConfig, ModelProvider } from '../../api/types';
import {
  CONTEXT_PRESETS,
  DEFAULT_MAX_INPUT,
  DEFAULT_MAX_OUTPUT,
  OUTPUT_PRESETS,
  TokenPresets,
  type ConfigFormValues,
} from './modelConfigShared';

interface Props {
  form: FormInstance<ConfigFormValues>;
  open: boolean;
  editing: ModelConfig | null;
  configs: ModelConfig[];
  providers: ModelProvider[];
  localModels: LocalModelInfo[];
  saving: boolean;
  onCancel: () => void;
  onOk: () => void;
}

export default function ModelConfigFormModal({
  form,
  open,
  editing,
  configs,
  providers,
  localModels,
  saving,
  onCancel,
  onOk,
}: Props) {
  const kind = Form.useWatch('kind', form);
  const provider = Form.useWatch('provider', form);
  const maxInput = Form.useWatch('max_input_tokens', form);
  const maxOutput = Form.useWatch('max_output_tokens', form);
  const thinkingSupported = providers.find((p) => p.id === provider)?.thinking_supported ?? false;
  // 本地 ONNX：仅 embedding 类型可选，模型文件内置于 backend/models/。
  const isLocal = kind === 'embedding' && provider === 'local';

  return (
    <Modal
      title={editing ? '编辑模型' : '添加模型'}
      open={open}
      onCancel={onCancel}
      onOk={onOk}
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
  );
}
