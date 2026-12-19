import {
  ApiOutlined,
  BookOutlined,
  ClockCircleOutlined,
  DeleteOutlined,
  KeyOutlined,
  LogoutOutlined,
  MessageOutlined,
  PlusOutlined,
  SettingOutlined,
  ThunderboltOutlined,
  UserOutlined,
} from '@ant-design/icons';
import {
  Avatar,
  Dropdown,
  Form,
  Input,
  Layout,
  Menu,
  Modal,
  Popconfirm,
  Spin,
  Tag,
  message,
} from 'antd';
import { useEffect, useState, type UIEvent } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import { useAuth } from '../stores/auth';
import { useChat } from '../stores/chat';
import logo from '../../logo.png';

const MENU_ITEMS = [
  { key: '/chat', icon: <PlusOutlined />, label: '新建对话' },
  { key: '/tasks', icon: <ClockCircleOutlined />, label: '定时任务' },
  { key: '/skills', icon: <ThunderboltOutlined />, label: 'Skill 管理' },
  { key: '/mcp', icon: <ApiOutlined />, label: 'MCP 管理' },
  { key: '/knowledge', icon: <BookOutlined />, label: '知识库' },
  { key: '/settings', icon: <SettingOutlined />, label: '设置' },
];

export default function AppLayout() {
  const navigate = useNavigate();
  const location = useLocation();
  const { user, logout } = useAuth();
  // Select only what the sidebar needs: streaming message updates must not
  // re-render the whole layout on every token.
  const conversations = useChat((s) => s.conversations);
  const convHasMore = useChat((s) => s.convHasMore);
  const convLoading = useChat((s) => s.convLoading);
  const activeId = useChat((s) => s.activeId);
  const loadConversations = useChat((s) => s.loadConversations);
  const loadMoreConversations = useChat((s) => s.loadMoreConversations);
  const selectConversation = useChat((s) => s.selectConversation);
  const deleteConversation = useChat((s) => s.deleteConversation);
  const newChat = useChat((s) => s.newChat);
  const [pwdOpen, setPwdOpen] = useState(false);
  const [pwdLoading, setPwdLoading] = useState(false);
  const [pwdForm] = Form.useForm();

  useEffect(() => {
    void loadConversations();
  }, [loadConversations]);

  const changePassword = async () => {
    const values = await pwdForm.validateFields();
    setPwdLoading(true);
    try {
      await api('/auth/password', {
        method: 'POST',
        body: JSON.stringify({
          old_password: values.old_password,
          new_password: values.new_password,
        }),
      });
      message.success('密码已修改');
      setPwdOpen(false);
      pwdForm.resetFields();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '修改失败');
    } finally {
      setPwdLoading(false);
    }
  };

  const onMenuClick = (key: string) => {
    if (key === '/chat') newChat();
    navigate(key);
  };

  const openConversation = (id: number) => {
    navigate('/chat');
    void selectConversation(id);
  };

  const onHistoryScroll = (e: UIEvent<HTMLDivElement>) => {
    const el = e.currentTarget;
    if (convHasMore && !convLoading && el.scrollTop + el.clientHeight >= el.scrollHeight - 24) {
      void loadMoreConversations();
    }
  };

  return (
    <Layout className="app-shell">
      <Layout.Sider
        width={248}
        breakpoint="lg"
        collapsedWidth={0}
        className="app-sider"
        theme="light"
      >
        <div className="brand">
          <img className="brand-mark" src={logo} alt="Gantry" />
          <span className="brand-name">Gantry</span>
        </div>
        <Menu
          mode="inline"
          items={MENU_ITEMS}
          selectedKeys={location.pathname === '/chat' && activeId !== null ? [] : [location.pathname]}
          onClick={({ key }) => onMenuClick(key)}
          style={{ borderInlineEnd: 'none', padding: '0 10px' }}
        />
        <div className="history-section">
          <div className="history-title">历史对话</div>
          <div className="history-list" onScroll={onHistoryScroll}>
            {conversations.map((conv) => (
              <div
                key={conv.id}
                className={`conv-item${
                  location.pathname === '/chat' && conv.id === activeId ? ' active' : ''
                }`}
                onClick={() => openConversation(conv.id)}
              >
                <MessageOutlined style={{ color: '#9ca3af', fontSize: 13 }} />
                <span className="conv-item-title">{conv.title}</span>
                <Popconfirm
                  title="删除该会话？"
                  description="聊天记录将一并删除"
                  onConfirm={(e) => {
                    e?.stopPropagation();
                    void deleteConversation(conv.id).catch((err) =>
                      message.error(err instanceof Error ? err.message : '删除失败'),
                    );
                  }}
                  onCancel={(e) => e?.stopPropagation()}
                >
                  <DeleteOutlined
                    className="conv-item-delete"
                    onClick={(e) => e.stopPropagation()}
                  />
                </Popconfirm>
              </div>
            ))}
            {conversations.length === 0 && !convLoading && (
              <div style={{ textAlign: 'center', color: '#c0c4cc', padding: 16, fontSize: 12.5 }}>
                暂无历史对话
              </div>
            )}
            {convLoading && (
              <div style={{ textAlign: 'center', padding: '8px 0' }}>
                <Spin size="small" />
              </div>
            )}
          </div>
        </div>
      </Layout.Sider>
      <Layout>
        <Layout.Header className="app-header">
          <Dropdown
            menu={{
              items: [
                {
                  key: 'password',
                  icon: <KeyOutlined />,
                  label: '修改密码',
                  onClick: () => setPwdOpen(true),
                },
                {
                  key: 'logout',
                  icon: <LogoutOutlined />,
                  label: '退出登录',
                  onClick: () => {
                    logout();
                    navigate('/login', { replace: true });
                  },
                },
              ],
            }}
            placement="bottomRight"
          >
            <div style={{ cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 10 }}>
              <Avatar style={{ background: '#4f46e5' }} icon={<UserOutlined />} />
              <span style={{ fontWeight: 500 }}>{user?.username}</span>
              {user?.role === 'admin' && <Tag color="purple">管理员</Tag>}
            </div>
          </Dropdown>
        </Layout.Header>
        <Layout.Content className="app-content">
          <Outlet />
        </Layout.Content>
      </Layout>
      <Modal
        title="修改密码"
        open={pwdOpen}
        onCancel={() => setPwdOpen(false)}
        onOk={() => void changePassword()}
        confirmLoading={pwdLoading}
        destroyOnClose
      >
        <Form form={pwdForm} layout="vertical" style={{ marginTop: 16 }}>
          <Form.Item
            name="old_password"
            label="原密码"
            rules={[{ required: true, message: '请输入原密码' }]}
          >
            <Input.Password autoComplete="current-password" />
          </Form.Item>
          <Form.Item
            name="new_password"
            label="新密码"
            rules={[
              { required: true, message: '请输入新密码' },
              { min: 6, message: '密码至少 6 位' },
            ]}
          >
            <Input.Password autoComplete="new-password" />
          </Form.Item>
          <Form.Item
            name="confirm"
            label="确认新密码"
            dependencies={['new_password']}
            rules={[
              { required: true, message: '请确认新密码' },
              ({ getFieldValue }) => ({
                validator(_, value) {
                  if (!value || getFieldValue('new_password') === value) {
                    return Promise.resolve();
                  }
                  return Promise.reject(new Error('两次输入的密码不一致'));
                },
              }),
            ]}
          >
            <Input.Password autoComplete="new-password" />
          </Form.Item>
        </Form>
      </Modal>
    </Layout>
  );
}