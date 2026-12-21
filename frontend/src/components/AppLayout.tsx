import {
  ApiOutlined,
  BookOutlined,
  ClockCircleOutlined,
  DeleteOutlined,
  GithubOutlined,
  LogoutOutlined,
  MessageOutlined,
  PlusOutlined,
  SearchOutlined,
  SettingOutlined,
  ThunderboltOutlined,
  UserOutlined,
} from '@ant-design/icons';
import {
  Alert,
  Avatar,
  Button,
  Dropdown,
  Flex,
  Form,
  Input,
  Layout,
  Menu,
  Modal,
  Popconfirm,
  Progress,
  Spin,
  Tag,
  Tooltip,
  message,
} from 'antd';
import { useEffect, useRef, useState, type UIEvent } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import type { UsageStats, User } from '../api/types';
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

const formatBytes = (bytes: number) => {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${bytes} B`;
};

// 高于阈值时圆环变红提醒。
const usageColor = (percent: number, base: string) => (percent >= 90 ? '#ef4444' : base);

export default function AppLayout() {
  const navigate = useNavigate();
  const location = useLocation();
  const { user, demoMode, logout, setUser } = useAuth();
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
  const searchConversations = useChat((s) => s.searchConversations);
  const newChat = useChat((s) => s.newChat);
  const [pwdOpen, setPwdOpen] = useState(false);
  const [pwdLoading, setPwdLoading] = useState(false);
  const [pwdForm] = Form.useForm();
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchText, setSearchText] = useState('');
  const [usage, setUsage] = useState<UsageStats | null>(null);
  const searchTimer = useRef<number | undefined>(undefined);
  const historyListRef = useRef<HTMLDivElement>(null);
  // List length when the last auto-fill started. A failed or fully deduped page
  // leaves the length unchanged; keying on it prevents endless retry loops.
  const fillAttemptLenRef = useRef(-1);

  useEffect(() => {
    void loadConversations();
  }, [loadConversations]);

  // Scroll paging needs an overflowing list. After deletes (or on tall screens)
  // the loaded history may fit without scrolling, so pull the next page here.
  useEffect(() => {
    const el = historyListRef.current;
    if (!el || !convHasMore || convLoading) return;
    if (el.scrollHeight > el.clientHeight) return;
    if (fillAttemptLenRef.current === conversations.length) return;
    fillAttemptLenRef.current = conversations.length;
    void loadMoreConversations().catch(() => undefined);
  }, [conversations, convHasMore, convLoading, loadMoreConversations]);

  useEffect(() => {
    let alive = true;
    const fetchUsage = () =>
      void api<UsageStats>('/files/usage')
        .then((data) => {
          if (alive) setUsage(data);
        })
        .catch(() => {});
    fetchUsage();
    const timer = window.setInterval(fetchUsage, 30000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, []);

  useEffect(() => () => window.clearTimeout(searchTimer.current), []);

  const doSearch = (value: string) => {
    window.clearTimeout(searchTimer.current);
    void searchConversations(value).catch((err) =>
      message.error(err instanceof Error ? err.message : '搜索失败'),
    );
  };

  const onSearchChange = (value: string) => {
    setSearchText(value);
    window.clearTimeout(searchTimer.current);
    searchTimer.current = window.setTimeout(() => doSearch(value), 300);
  };

  const toggleSearch = () => {
    window.clearTimeout(searchTimer.current);
    if (searchOpen) {
      // Closing the search box restores the full history.
      setSearchText('');
      doSearch('');
    }
    setSearchOpen(!searchOpen);
  };

  const saveProfile = async () => {
    const values = await pwdForm.validateFields();
    setPwdLoading(true);
    try {
      const updated = await api<User>('/auth/password', {
        method: 'POST',
        body: JSON.stringify({
          nickname: values.nickname,
          // 新密码留空则只改昵称。
          ...(values.new_password
            ? { old_password: values.old_password, new_password: values.new_password }
            : {}),
        }),
      });
      setUser(updated);
      message.success('已保存');
      setPwdOpen(false);
      pwdForm.resetFields();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '保存失败');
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
          <div className="history-title">
            <span>历史对话</span>
            <Button
              type="text"
              size="small"
              icon={<SearchOutlined />}
              onClick={toggleSearch}
              style={searchOpen ? { color: '#4f46e5' } : undefined}
            />
          </div>
          {searchOpen && (
            <div className="history-search">
              <Input
                size="small"
                allowClear
                autoFocus
                prefix={<SearchOutlined style={{ color: '#c0c4cc' }} />}
                placeholder="搜索对话标题"
                value={searchText}
                onChange={(e) => onSearchChange(e.target.value)}
                onPressEnter={() => doSearch(searchText)}
              />
            </div>
          )}
          <div className="history-list" ref={historyListRef} onScroll={onHistoryScroll}>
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
                {searchText.trim() ? '未找到相关对话' : '暂无历史对话'}
              </div>
            )}
            {convLoading && (
              <div style={{ textAlign: 'center', padding: '8px 0' }}>
                <Spin size="small" />
              </div>
            )}
          </div>
        </div>
        {usage && (
          <Flex className="sider-usage" justify="space-evenly" align="center">
            <Tooltip
              title={`内存已用 ${formatBytes(usage.memory.used)} / ${formatBytes(usage.memory.total)}`}
            >
              <Progress
                type="circle"
                size={46}
                percent={Math.round(usage.memory.percent)}
                strokeColor={usageColor(usage.memory.percent, '#4f46e5')}
                format={(p) => (
                  <span className="usage-ring-text">
                    <span>{p}%</span>
                    <span className="usage-ring-label">内存</span>
                  </span>
                )}
              />
            </Tooltip>
            <Tooltip
              title={`工作空间已用 ${formatBytes(usage.disk.used)} / 磁盘总容量 ${formatBytes(usage.disk.total)}`}
            >
              <Progress
                type="circle"
                size={46}
                percent={Number(usage.disk.percent.toFixed(1))}
                strokeColor={usageColor(usage.disk.percent, '#10b981')}
                format={(p) => (
                  <span className="usage-ring-text">
                    <span>{p}%</span>
                    <span className="usage-ring-label">磁盘</span>
                  </span>
                )}
              />
            </Tooltip>
          </Flex>
        )}
      </Layout.Sider>
      <Layout>
        <Layout.Header className="app-header">
          <Tooltip title="GitHub 仓库">
            <Button
              type="text"
              icon={<GithubOutlined style={{ fontSize: 18 }} />}
              href="https://gitee.com/agricultureiot/gantry-harness.git"
              target="_blank"
              rel="noopener noreferrer"
              style={{ marginRight: 8 }}
            />
          </Tooltip>
          <Dropdown
            menu={{
              items: [
                {
                  key: 'profile',
                  icon: <UserOutlined />,
                  label: '个人设置',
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
            <Flex align="center" gap={10} style={{ cursor: 'pointer' }}>
              <Avatar style={{ background: '#4f46e5' }} icon={<UserOutlined />} />
              <span style={{ fontWeight: 500 }}>{user?.nickname || user?.username}</span>
              {user?.role === 'admin' && <Tag color="purple">管理员</Tag>}
            </Flex>
          </Dropdown>
        </Layout.Header>
        <Layout.Content className="app-content">
          <Outlet />
        </Layout.Content>
      </Layout>
      <Modal
        title="个人设置"
        open={pwdOpen}
        onCancel={() => setPwdOpen(false)}
        onOk={() => void saveProfile()}
        okText="保存"
        confirmLoading={pwdLoading}
        destroyOnClose
      >
        <Form
          form={pwdForm}
          layout="vertical"
          style={{ marginTop: 16 }}
          initialValues={{ nickname: user?.nickname }}
        >
          <Form.Item
            name="nickname"
            label="昵称"
            rules={[
              { required: true, message: '请输入昵称' },
              { pattern: /^[\u4e00-\u9fa5]{1,6}$/, message: '昵称为 1-6 个汉字' },
            ]}
          >
            <Input placeholder="昵称（1-6 个汉字）" maxLength={6} />
          </Form.Item>
          {user?.role === 'admin' && demoMode ? (
            // 演示模式下管理员密码仅允许通过数据库修改，页面不提供改密入口。
            <Alert
              type="info"
              showIcon
              message="演示模式下管理员密码不支持在页面修改。"
            />
          ) : (
            <>
              <Form.Item
                name="old_password"
                label="原密码"
                dependencies={['new_password']}
                rules={[
                  ({ getFieldValue }) => ({
                    required: !!getFieldValue('new_password'),
                    message: '请输入原密码',
                  }),
                ]}
              >
                <Input.Password placeholder="不改密码可留空" autoComplete="current-password" />
              </Form.Item>
              <Form.Item
                name="new_password"
                label="新密码"
                rules={[{ min: 6, message: '密码至少 6 位' }]}
              >
                <Input.Password placeholder="留空则不修改密码" autoComplete="new-password" />
              </Form.Item>
              <Form.Item
                name="confirm"
                label="确认新密码"
                dependencies={['new_password']}
                rules={[
                  ({ getFieldValue }) => ({
                    required: !!getFieldValue('new_password'),
                    message: '请确认新密码',
                  }),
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
            </>
          )}
        </Form>
      </Modal>
    </Layout>
  );
}