// Shared constants, helpers and small widgets for the model-config tab
// and its form modal.

import { Flex, Tag, Typography } from 'antd';

export const DEFAULT_MAX_INPUT = 1_000_000;
export const DEFAULT_MAX_OUTPUT = 128_000;
// image 为预留类型：仅配置存储，生成功能尚未开放。
export const KIND_LABEL: Record<string, string> = {
  chat: '对话',
  embedding: 'Embedding',
  image: '图像生成',
};
export const KIND_COLOR: Record<string, string> = {
  chat: 'blue',
  embedding: 'cyan',
  image: 'magenta',
};
export const CONTEXT_PRESETS = [8_000, 32_000, 64_000, 128_000, 200_000, 1_000_000];
export const OUTPUT_PRESETS = [4_000, 8_000, 16_000, 32_000, 64_000, 128_000];

export function formatTokens(v: number): string {
  if (v >= 1_000_000) return `${parseFloat((v / 1_000_000).toFixed(2))}M`;
  if (v >= 1_000) return `${parseFloat((v / 1_000).toFixed(1))}K`;
  return String(v);
}

export function TokenPresets({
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

export interface ConfigFormValues {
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
