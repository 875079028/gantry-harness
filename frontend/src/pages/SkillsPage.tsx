import {
  DeleteOutlined,
  InboxOutlined,
  ReloadOutlined,
  ThunderboltOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import {
  Alert,
  Badge,
  Button,
  Card,
  Col,
  Collapse,
  Descriptions,
  Drawer,
  Empty,
  Flex,
  Popconfirm,
  Row,
  Spin,
  Switch,
  Tag,
  Tooltip,
  Typography,
  Upload,
  message,
} from 'antd';
import dayjs from 'dayjs';
import { useCallback, useEffect, useState } from 'react';
import { api } from '../api/client';
import type { Skill, SkillContent } from '../api/types';
import Markdown from '../components/chat/Markdown';
import { useAuth } from '../stores/auth';

type ContentResult =
  | { ok: true; data: SkillContent }
  | { ok: false; detail: string };

export default function SkillsPage() {
  const user = useAuth((s) => s.user);
  const demoMode = useAuth((s) => s.demoMode);
  const isAdmin = user?.role === 'admin';
  const [skills, setSkills] = useState<Skill[]>([]);
  const [loading, setLoading] = useState(false);
  const [uploading, setUploading] = useState(false);
  // SKILL.md 内容缓存：点开详情才加载，与 MCP 页懒探测一致
  const [contents, setContents] = useState<Record<number, ContentResult>>({});
  const [fetching, setFetching] = useState<Record<number, boolean>>({});
  const [detailId, setDetailId] = useState<number | null>(null);

  const loadContent = useCallback(async (skill: Skill) => {
    setFetching((m) => ({ ...m, [skill.id]: true }));
    try {
      const data = await api<SkillContent>(`/skills/${skill.id}/content`);
      setContents((m) => ({ ...m, [skill.id]: { ok: true, data } }));
    } catch (err) {
      setContents((m) => ({
        ...m,
        [skill.id]: { ok: false, detail: err instanceof Error ? err.message : '加载失败' },
      }));
    } finally {
      setFetching((m) => ({ ...m, [skill.id]: false }));
    }
  }, []);

  const refresh = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      setSkills(await api<Skill[]>('/skills'));
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // 从列表派生，启用/删除后抽屉内容自动同步
  const detail = skills.find((s) => s.id === detailId) ?? null;
  const detailContent = detail ? contents[detail.id] : undefined;
  const detailFetching = detail ? fetching[detail.id] : false;

  const uploadZip = async (file: File) => {
    setUploading(true);
    try {
      const form = new FormData();
      form.append('file', file);
      const skill = await api<Skill>('/skills', { method: 'POST', body: form });
      message.success(`Skill「${skill.name}」安装成功`);
      // 同名替换后内容可能已变，丢弃缓存，下次点开详情重新加载
      setContents({});
      await refresh(true);
    } catch (err) {
      message.error(err instanceof Error ? err.message : '安装失败');
    } finally {
      setUploading(false);
    }
  };

  const toggle = async (skill: Skill, enabled: boolean) => {
    // 乐观更新：开关立即生效，失败时回滚，避免全量刷新导致卡片闪烁
    setSkills((list) => list.map((s) => (s.id === skill.id ? { ...s, enabled } : s)));
    try {
      await api(`/skills/${skill.id}?enabled=${enabled}`, { method: 'PATCH' });
    } catch (err) {
      setSkills((list) =>
        list.map((s) => (s.id === skill.id ? { ...s, enabled: skill.enabled } : s)),
      );
      message.error(err instanceof Error ? err.message : '操作失败');
    }
  };

  const remove = async (skill: Skill) => {
    try {
      await api(`/skills/${skill.id}`, { method: 'DELETE' });
      message.success('已删除');
      setSkills((list) => list.filter((s) => s.id !== skill.id));
      setContents((m) => {
        const next = { ...m };
        delete next[skill.id];
        return next;
      });
    } catch (err) {
      message.error(err instanceof Error ? err.message : '删除失败');
    }
  };

  return (
    <div>
      <Flex justify="space-between" align="center" style={{ marginBottom: 16 }}>
        <div>
          <Typography.Title level={4} style={{ margin: 0 }}>
            已安装 Skill
          </Typography.Title>
          <Typography.Text type="secondary" style={{ fontSize: 13 }}>
            上传 zip 安装（须包含 SKILL.md），同名自动替换；启用的 Skill 会注入所有对话。点击卡片查看 SKILL.md
          </Typography.Text>
        </div>
        {isAdmin && (
          <Upload
            accept=".zip"
            showUploadList={false}
            beforeUpload={(file) => {
              void uploadZip(file as File);
              return false;
            }}
          >
            <Button type="primary" icon={<UploadOutlined />} loading={uploading}>
              上传 zip
            </Button>
          </Upload>
        )}
      </Flex>

      {skills.length === 0 && !loading ? (
        <Card>
          <Empty
            image={<InboxOutlined style={{ fontSize: 48, color: '#c7d2fe' }} />}
            description={
              <Typography.Text type="secondary">
                暂无 Skill，上传一个包含 SKILL.md 的 zip 试试
              </Typography.Text>
            }
          />
        </Card>
      ) : (
        <Row gutter={[16, 16]}>
          {skills.map((skill) => (
            <Col key={skill.id} xs={24} sm={12} lg={8} xl={6}>
              <Card
                hoverable
                loading={loading}
                style={{ height: '100%' }}
                styles={{ body: { padding: 16 } }}
                onClick={() => {
                  setDetailId(skill.id);
                  // 懒加载：点开详情才拉取 SKILL.md，结果缓存
                  if (!contents[skill.id]) void loadContent(skill);
                }}
              >
                <Flex align="center" gap={8}>
                  <ThunderboltOutlined style={{ color: '#4f46e5', fontSize: 16 }} />
                  <span style={{ fontWeight: 600, fontFamily: 'monospace' }}>
                    {skill.name}
                  </span>
                  {!skill.enabled && <Tag>已禁用</Tag>}
                </Flex>
                <p
                  style={{
                    color: '#6b7280',
                    fontSize: 12.5,
                    minHeight: 40,
                    margin: '10px 0',
                    display: '-webkit-box',
                    WebkitLineClamp: 2,
                    WebkitBoxOrient: 'vertical',
                    overflow: 'hidden',
                  }}
                >
                  {skill.description || '（无描述）'}
                </p>
                <Flex justify="space-between" align="center">
                  <span style={{ color: '#c0c4cc', fontSize: 12 }}>
                    {dayjs(skill.updated_at).format('MM-DD HH:mm')}
                  </span>
                  {isAdmin && (
                    <Flex
                      align="center"
                      gap={8}
                      onClick={(e) => e.stopPropagation()}
                    >
                      <Tooltip title={demoMode ? '演示模式下不可修改' : skill.enabled ? '禁用' : '启用'}>
                        <Switch
                          size="small"
                          checked={skill.enabled}
                          disabled={demoMode}
                          onChange={(checked) => void toggle(skill, checked)}
                        />
                      </Tooltip>
                      <Tooltip title={demoMode ? '演示模式下不可删除' : ''}>
                        <Popconfirm
                          title="删除该 Skill？"
                          description="目录文件将一并删除"
                          disabled={demoMode}
                          onConfirm={() => void remove(skill)}
                        >
                          <span>
                            <Button size="small" type="text" danger icon={<DeleteOutlined />} disabled={demoMode} />
                          </span>
                        </Popconfirm>
                      </Tooltip>
                    </Flex>
                  )}
                </Flex>
              </Card>
            </Col>
          ))}
        </Row>
      )}

      <Drawer
        title={
          detail && (
            <Flex align="center" gap={8}>
              <ThunderboltOutlined style={{ color: '#4f46e5' }} />
              <span style={{ fontFamily: 'monospace' }}>{detail.name}</span>
              {!detail.enabled && <Tag>已禁用</Tag>}
            </Flex>
          )
        }
        width={620}
        open={!!detail}
        onClose={() => setDetailId(null)}
        extra={
          detail && (
            <Button
              size="small"
              icon={<ReloadOutlined />}
              loading={detailFetching}
              onClick={() => void loadContent(detail)}
            >
              重新加载
            </Button>
          )
        }
      >
        {detail && (
          <>
            <Descriptions
              size="small"
              column={1}
              bordered
              items={[
                {
                  key: 'description',
                  label: '描述',
                  children: detail.description || '（无描述）',
                },
                {
                  key: 'status',
                  label: '状态',
                  children: detail.enabled ? (
                    <Badge status="success" text={<span style={{ fontSize: 12, color: '#6b7280' }}>已启用</span>} />
                  ) : (
                    <Badge status="default" text={<span style={{ fontSize: 12, color: '#9ca3af' }}>已禁用</span>} />
                  ),
                },
                {
                  key: 'updated',
                  label: '更新时间',
                  children: dayjs(detail.updated_at).format('YYYY-MM-DD HH:mm'),
                },
              ]}
            />

            <Typography.Title level={5} style={{ marginTop: 20 }}>
              SKILL.md
            </Typography.Title>

            {detailFetching && !detailContent ? (
              <Flex vertical align="center" gap={12} style={{ padding: 32 }}>
                <Spin />
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  正在加载 SKILL.md…
                </Typography.Text>
              </Flex>
            ) : detailContent && !detailContent.ok ? (
              <Alert
                type="error"
                showIcon
                message="无法读取 SKILL.md"
                description={detailContent.detail}
              />
            ) : detailContent ? (
              <>
                {Object.keys(detailContent.data.meta).length > 0 && (
                  <Collapse
                    size="small"
                    style={{ marginBottom: 16 }}
                    items={[
                      {
                        key: 'meta',
                        label: 'Frontmatter 元数据',
                        children: (
                          <pre
                            style={{
                              margin: 0,
                              fontSize: 12,
                              fontFamily: 'monospace',
                              whiteSpace: 'pre-wrap',
                              wordBreak: 'break-all',
                            }}
                          >
                            {JSON.stringify(detailContent.data.meta, null, 2)}
                          </pre>
                        ),
                      },
                    ]}
                  />
                )}
                <Markdown text={detailContent.data.content} />
              </>
            ) : null}
          </>
        )}
      </Drawer>
    </div>
  );
}