import { BellOutlined, PlusOutlined } from '@ant-design/icons';
import {
  Button,
  Card,
  Col,
  Empty,
  Flex,
  Form,
  Input,
  Modal,
  Row,
  Select,
  Switch,
  Tag,
  Typography,
  message,
} from 'antd';
import { useState } from 'react';
import { useAuth } from '../stores/auth';

type ChannelType = 'wecom' | 'dingtalk' | 'feishu';

interface ChannelFormValues {
  name: string;
  type: ChannelType;
  webhook: string;
  secret?: string;
  keywords?: string[];
  format: string;
  at?: string[];
  at_all: boolean;
  enabled: boolean;
}

interface ChannelMeta {
  label: string;
  color: string;
  webhookPlaceholder: string;
  // Webhook 获取路径，显示在输入框下方
  webhookHelp: string;
  // 钉钉「加签」/ 飞书「签名校验」的密钥；企业微信群机器人仅凭 key 鉴权，无此项
  secret?: { label: string; tooltip: string; prefix?: string };
  // 钉钉 / 飞书安全设置里的「自定义关键词」，最多 10 个，消息须至少命中其一
  hasKeywords?: boolean;
  formats: { value: string; label: string }[];
  atLabel: string;
  atPlaceholder: string;
  atTooltip: string;
}

// 三家群机器人的接入差异均取自各自官方文档：
// 企业微信 https://developer.work.weixin.qq.com/document/path/91770
// 钉钉     https://open.dingtalk.com/document/robots/custom-robot-access
// 飞书     https://open.feishu.cn/document/client-docs/bot-v3/add-custom-bot
const CHANNEL_META: Record<ChannelType, ChannelMeta> = {
  wecom: {
    label: '企业微信',
    color: 'green',
    webhookPlaceholder: 'https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=...',
    webhookHelp: '群聊右键「管理聊天信息」→ 添加群机器人 → 复制 Webhook 地址；key 即唯一凭证，无加签 / 关键词等安全设置',
    formats: [
      { value: 'text', label: '文本（text）' },
      { value: 'markdown', label: 'Markdown' },
    ],
    atLabel: '@提醒（手机号）',
    atPlaceholder: '群成员手机号，回车添加',
    atTooltip: '对应 mentioned_mobile_list，可提醒群内指定成员',
  },
  dingtalk: {
    label: '钉钉',
    color: 'blue',
    webhookPlaceholder: 'https://oapi.dingtalk.com/robot/send?access_token=...',
    webhookHelp: '群设置 → 智能群助手 → 添加机器人 → 自定义 → 复制 Webhook 地址',
    secret: {
      label: '加签密钥',
      tooltip: '安全设置选择「加签」时填写：机器人页面上 SEC 开头的字符串，请求时以 timestamp + "\\n" + 密钥做 HmacSHA256 签名',
      prefix: 'SEC',
    },
    hasKeywords: true,
    formats: [
      { value: 'text', label: '文本（text）' },
      { value: 'markdown', label: 'Markdown' },
    ],
    atLabel: '@提醒（手机号）',
    atPlaceholder: '群成员手机号，回车添加',
    atTooltip: '对应 atMobiles，可提醒群内指定成员',
  },
  feishu: {
    label: '飞书',
    color: 'geekblue',
    webhookPlaceholder: 'https://open.feishu.cn/open-apis/bot/v2/hook/...',
    webhookHelp: '群设置 → 群机器人 → 添加机器人 → 自定义机器人 → 复制 Webhook 地址',
    secret: {
      label: '签名校验密钥',
      tooltip: '安全设置开启「签名校验」时填写：请求时以 timestamp + "\\n" + 密钥为 HmacSHA256 密钥计算签名',
    },
    hasKeywords: true,
    formats: [
      { value: 'text', label: '文本（text）' },
      { value: 'post', label: '富文本（post）' },
      { value: 'interactive', label: '卡片（interactive）' },
    ],
    atLabel: '@提醒（成员 open_id）',
    atPlaceholder: '如 ou_xxx，回车添加',
    atTooltip: '消息中以 <at user_id="ou_xxx"> 提醒指定成员',
  },
};

const TYPE_OPTIONS = (Object.keys(CHANNEL_META) as ChannelType[]).map((t) => ({
  value: t,
  label: CHANNEL_META[t].label,
}));

export default function NotificationsPage() {
  const isAdmin = useAuth((s) => s.user?.role === 'admin');
  const [modalOpen, setModalOpen] = useState(false);
  const [form] = Form.useForm<ChannelFormValues>();
  const type = Form.useWatch('type', form) ?? 'wecom';
  const meta = CHANNEL_META[type] ?? CHANNEL_META.wecom;

  const openCreate = () => {
    form.resetFields();
    form.setFieldsValue({ type: 'wecom', format: 'text', at_all: false, enabled: true });
    setModalOpen(true);
  };

  // 切换通道类型后，上一家的签名 / 关键词 / 格式 / @ 字段不再适用；
  // 顺手清掉名称 / Webhook 上残留的校验错误，下次点确定再重新校验
  const onTypeChange = (next: ChannelType) => {
    form.resetFields(['secret', 'keywords', 'at']);
    form.setFields([
      { name: 'name', errors: [] },
      { name: 'webhook', errors: [] },
    ]);
    form.setFieldValue('format', CHANNEL_META[next].formats[0].value);
  };

  const submit = async () => {
    try {
      await form.validateFields();
    } catch {
      return; // 校验错误由 Form 自身展示
    }
    // 演示功能：服务端未提供通道接口，确认时仅提示、不保存。
    message.warning('演示模式不允许添加');
  };

  return (
    <div>
      <Flex justify="space-between" align="center" style={{ marginBottom: 16 }}>
        <div>
          <Typography.Title level={4} style={{ margin: 0 }}>
            通知通道
          </Typography.Title>
          <Typography.Text type="secondary" style={{ fontSize: 13 }}>
            对接企业微信 / 钉钉 / 飞书群机器人，把任务结果与告警推送到群聊
          </Typography.Text>
        </div>
        {isAdmin && (
          <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
            添加通道
          </Button>
        )}
      </Flex>

      <Card>
        <Empty
          image={<BellOutlined style={{ fontSize: 48, color: '#c7d2fe' }} />}
          description={
            <Flex vertical align="center" gap={8}>
              <Typography.Text type="secondary">暂无通知通道</Typography.Text>
              <Flex gap={4}>
                {TYPE_OPTIONS.map((t) => (
                  <Tag key={t.value} color={CHANNEL_META[t.value].color}>
                    {t.label}
                  </Tag>
                ))}
              </Flex>
            </Flex>
          }
        />
      </Card>

      <Modal
        title="添加通道"
        open={modalOpen}
        onCancel={() => setModalOpen(false)}
        onOk={() => void submit()}
        okText="确定"
        width={560}
        destroyOnClose
      >
        <Form form={form} layout="vertical" style={{ marginTop: 16 }}>
          <Form.Item
            name="name"
            label="名称"
            rules={[
              { required: true, message: '请输入名称' },
              { max: 32, message: '名称最多 32 个字符' },
            ]}
          >
            <Input placeholder="如：运维告警群" maxLength={32} />
          </Form.Item>
          <Form.Item name="type" label="通道类型" rules={[{ required: true }]}>
            <Select options={TYPE_OPTIONS} onChange={(v) => onTypeChange(v)} />
          </Form.Item>
          <Form.Item
            name="webhook"
            label="Webhook 地址"
            extra={meta.webhookHelp}
            rules={[
              { required: true, message: '请填写 Webhook 地址' },
              { pattern: /^https?:\/\/\S+$/, message: '须以 http(s):// 开头' },
            ]}
          >
            <Input placeholder={meta.webhookPlaceholder} style={{ fontFamily: 'monospace' }} />
          </Form.Item>
          {meta.secret && (
            <Form.Item
              name="secret"
              label={meta.secret.label}
              tooltip={meta.secret.tooltip}
              rules={
                meta.secret.prefix
                  ? [
                      {
                        pattern: new RegExp(`^${meta.secret.prefix}\\w+$`),
                        message: `须以 ${meta.secret.prefix} 开头`,
                      },
                    ]
                  : []
              }
            >
              <Input.Password placeholder="未开启对应安全设置可留空" autoComplete="off" />
            </Form.Item>
          )}
          {meta.hasKeywords && (
            <Form.Item
              name="keywords"
              label="自定义关键词"
              tooltip="机器人安全设置选择「自定义关键词」时填写，最多 10 个；消息须至少包含其中 1 个才能发送"
            >
              <Select
                mode="tags"
                maxCount={10}
                tokenSeparators={[',', '，', '\n']}
                placeholder="回车添加，可留空"
              />
            </Form.Item>
          )}
          <Form.Item name="format" label="消息格式" rules={[{ required: true }]}>
            <Select options={meta.formats} />
          </Form.Item>
          <Form.Item
            name="at"
            label={meta.atLabel}
            tooltip={meta.atTooltip}
            rules={
              type === 'feishu'
                ? []
                : [
                    {
                      validator: (_, values: string[] | undefined) =>
                        (values ?? []).every((v) => /^1\d{10}$/.test(v))
                          ? Promise.resolve()
                          : Promise.reject(new Error('请输入 11 位手机号')),
                    },
                  ]
            }
          >
            <Select
              mode="tags"
              tokenSeparators={[',', '，', '\n']}
              placeholder={meta.atPlaceholder}
            />
          </Form.Item>
          <Row gutter={16}>
            <Col span={12}>
              <Form.Item name="at_all" label="@所有人" valuePropName="checked">
                <Switch />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="enabled" label="启用" valuePropName="checked">
                <Switch />
              </Form.Item>
            </Col>
          </Row>
        </Form>
      </Modal>
    </div>
  );
}
