// System-wide switches (registration); demo mode locks them read-only.

import { Alert, Card, Flex, Switch, Tooltip, message } from 'antd';
import { useEffect, useState } from 'react';
import { api } from '../../api/client';
import type { SystemSettings } from '../../api/types';
import { useAuth } from '../../stores/auth';

export default function SystemTab() {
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
