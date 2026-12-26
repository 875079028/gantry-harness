import { Card, Tabs } from 'antd';
import { useAuth } from '../stores/auth';
import ModelConfigTab from './settings/ModelConfigTab';
import SecurityTab from './settings/SecurityTab';
import SystemTab from './settings/SystemTab';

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
