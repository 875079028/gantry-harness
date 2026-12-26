// Approval policy + sandbox switches for the "ask" permission mode.

import { DeleteOutlined, PlusOutlined } from '@ant-design/icons';
import {
  Button,
  Card,
  Flex,
  Input,
  Radio,
  Select,
  Spin,
  Switch,
  Tooltip,
  Typography,
  message,
} from 'antd';
import { useEffect, useState } from 'react';
import { api } from '../../api/client';
import type { SecuritySettings } from '../../api/types';
import { useAuth } from '../../stores/auth';

export default function SecurityTab() {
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
