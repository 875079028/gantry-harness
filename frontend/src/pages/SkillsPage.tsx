import {
  DeleteOutlined,
  InboxOutlined,
  ThunderboltOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import {
  Button,
  Card,
  Col,
  Empty,
  Flex,
  Popconfirm,
  Row,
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
import type { Skill } from '../api/types';
import { useAuth } from '../stores/auth';

export default function SkillsPage() {
  const user = useAuth((s) => s.user);
  const isAdmin = user?.role === 'admin';
  const [skills, setSkills] = useState<Skill[]>([]);
  const [loading, setLoading] = useState(false);
  const [uploading, setUploading] = useState(false);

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

  const uploadZip = async (file: File) => {
    setUploading(true);
    try {
      const form = new FormData();
      form.append('file', file);
      const skill = await api<Skill>('/skills', { method: 'POST', body: form });
      message.success(`Skill「${skill.name}」安装成功`);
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
            上传 zip 安装（须包含 SKILL.md），同名自动替换；启用的 Skill 会注入所有对话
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
                loading={loading}
                style={{ height: '100%' }}
                styles={{ body: { padding: 16 } }}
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
                    <Flex align="center" gap={8}>
                      <Tooltip title={skill.enabled ? '禁用' : '启用'}>
                        <Switch
                          size="small"
                          checked={skill.enabled}
                          onChange={(checked) => void toggle(skill, checked)}
                        />
                      </Tooltip>
                      <Popconfirm
                        title="删除该 Skill？"
                        description="目录文件将一并删除"
                        onConfirm={() => void remove(skill)}
                      >
                        <Button size="small" type="text" danger icon={<DeleteOutlined />} />
                      </Popconfirm>
                    </Flex>
                  )}
                </Flex>
              </Card>
            </Col>
          ))}
        </Row>
      )}
    </div>
  );
}