import { LockOutlined, MailOutlined, UserOutlined } from '@ant-design/icons';
import { Alert, Button, Form, Input, Tabs, message } from 'antd';
import { useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import type { SystemSettings } from '../api/types';
import { useAuth } from '../stores/auth';
import logo from '../../logo.png';

interface FormValues {
  username: string;
  password: string;
  nickname?: string;
  confirm?: string;
}

export default function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { user, login, register } = useAuth();
  const [tab, setTab] = useState('login');
  const [loading, setLoading] = useState(false);
  const [registrationOpen, setRegistrationOpen] = useState(true);
  const [form] = Form.useForm<FormValues>();

  useEffect(() => {
    if (user) navigate('/', { replace: true });
  }, [user, navigate]);

  useEffect(() => {
    api<SystemSettings>('/settings/public')
      .then((s) => setRegistrationOpen(s.registration_open))
      .catch(() => undefined);
  }, []);

  const submit = async (values: FormValues) => {
    setLoading(true);
    try {
      if (tab === 'login') {
        await login(values.username, values.password);
      } else {
        await register(values.username, values.password, values.nickname ?? '');
        message.success('注册成功');
      }
      const from = (location.state as { from?: string } | null)?.from ?? '/';
      navigate(from, { replace: true });
    } catch (err) {
      message.error(err instanceof Error ? err.message : '操作失败');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="login-page">
      <div className="login-brand">
        <img className="login-logo" src={logo} alt="Gantry" />
        <h1>Gantry</h1>
        <p>
          轻量级全功能 Agent Harness 平台，支持任务规划、工具调用、代码coding、人工审批与跨会话记忆。
        </p>
        <div className="login-features">
          <span>流式对话，思考 / 工具 / 规划全过程可视</span>
          <span>跨会话长期记忆，用户级数据隔离</span>
          <span>多模型切换，OpenAI 兼容协议</span>
          <span>敏感操作人工审批</span>
          <span>沙箱环境隔离，系统防护</span>
        </div>
      </div>
      <div className="login-form-side">
        <div className="login-card">
          <h2 style={{ marginBottom: 4 }}>开始使用</h2>
          <p style={{ color: '#9ca3af', marginTop: 0 }}>登录或注册账号</p>
          <Tabs
            activeKey={tab}
            onChange={(key) => {
              setTab(key);
              form.resetFields();
            }}
            items={[
              { key: 'login', label: '登录' },
              { key: 'register', label: '注册', disabled: !registrationOpen },
            ]}
          />
          {!registrationOpen && tab === 'register' && (
            <Alert type="warning" message="注册已关闭，请联系管理员" showIcon />
          )}
          <Form form={form} layout="vertical" onFinish={submit} size="large">
            <Form.Item
              name="username"
              rules={[
                { required: true, message: '请输入邮箱' },
                // 登录不校验格式（兼容旧账号），仅注册要求邮箱格式。
                ...(tab === 'register'
                  ? [{ type: 'email' as const, message: '邮箱格式不正确' }]
                  : []),
              ]}
            >
              <Input prefix={<MailOutlined />} placeholder="邮箱" autoComplete="email" />
            </Form.Item>
            {tab === 'register' && (
              <Form.Item
                name="nickname"
                rules={[
                  { required: true, message: '请输入昵称' },
                  { pattern: /^[\u4e00-\u9fa5]{1,6}$/, message: '昵称为 1-6 个汉字' },
                ]}
              >
                <Input prefix={<UserOutlined />} placeholder="昵称（1-6 个汉字）" maxLength={6} />
              </Form.Item>
            )}
            <Form.Item
              name="password"
              rules={[
                { required: true, message: '请输入密码' },
                { min: 6, message: '密码至少 6 位' },
              ]}
            >
              <Input.Password
                prefix={<LockOutlined />}
                placeholder="密码"
                autoComplete={tab === 'login' ? 'current-password' : 'new-password'}
              />
            </Form.Item>
            {tab === 'register' && (
              <Form.Item
                name="confirm"
                dependencies={['password']}
                rules={[
                  { required: true, message: '请确认密码' },
                  ({ getFieldValue }) => ({
                    validator(_, value) {
                      if (!value || getFieldValue('password') === value) {
                        return Promise.resolve();
                      }
                      return Promise.reject(new Error('两次输入的密码不一致'));
                    },
                  }),
                ]}
              >
                <Input.Password prefix={<LockOutlined />} placeholder="确认密码" />
              </Form.Item>
            )}
            <Button type="primary" htmlType="submit" block loading={loading}>
              {tab === 'login' ? '登 录' : '注 册'}
            </Button>
          </Form>
          {tab === 'register' && (
            <p style={{ color: '#9ca3af', fontSize: 12, marginTop: 16 }}>
              提示：默认管理员账号 admin / admin123456，登录后请及时修改密码。
            </p>
          )}
        </div>
      </div>
    </div>
  );
}