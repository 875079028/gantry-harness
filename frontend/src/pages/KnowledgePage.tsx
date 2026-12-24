import { BookOutlined, FileTextOutlined, PlusOutlined } from '@ant-design/icons';
import { Button, Card, Col, Flex, Pagination, Row, Tag, Typography, message } from 'antd';
import { useState } from 'react';

// 知识库后端尚未实现：先以演示数据对齐 MCP / Skill 的卡片网格样式，仅前端展示。
interface KnowledgeBase {
  id: number;
  name: string;
  description: string;
  docs: number;
  updatedAt: string;
}

const MOCK_BASES: KnowledgeBase[] = [
  {
    id: 1,
    name: '产品文档库',
    description: '产品手册、常见问题与版本发布说明，支持按版本检索全文。',
    docs: 24,
    updatedAt: '12-20 14:32',
  },
  {
    id: 2,
    name: '内部规章制度',
    description: '人事、财务与行政制度汇编，包含报销流程与考勤规定。',
    docs: 18,
    updatedAt: '12-19 09:15',
  },
  {
    id: 3,
    name: '技术架构文档',
    description: '核心系统设计文档、接口规范与架构决策记录（ADR）。',
    docs: 31,
    updatedAt: '12-18 17:40',
  },
  {
    id: 4,
    name: '售后知识库',
    description: '常见故障处理手册、备件清单与历史工单归档。',
    docs: 56,
    updatedAt: '12-16 11:08',
  },
  {
    id: 5,
    name: '行业标准汇编',
    description: '国家与行业标准原文，以及合规要求摘编。',
    docs: 12,
    updatedAt: '12-12 16:24',
  },
  {
    id: 6,
    name: '会议纪要库',
    description: '历次评审会与周会纪要，按项目与时间归档。',
    docs: 87,
    updatedAt: '12-22 10:00',
  },
  {
    id: 7,
    name: '合同模板库',
    description: '采购、销售与保密协议模板，附填写说明与审批要点。',
    docs: 15,
    updatedAt: '12-08 15:47',
  },
  {
    id: 8,
    name: '培训资料库',
    description: '新人入职培训课件、操作视频文字稿与考核题库。',
    docs: 22,
    updatedAt: '11-30 09:30',
  },
  {
    id: 9,
    name: '竞品调研库',
    description: '竞品分析报告、报价收集与市场动态简报。',
    docs: 9,
    updatedAt: '12-21 18:12',
  },
];

// 8 个恰是宽屏（xl=6，每行 4 卡）两整行，翻页观感整齐。
const PAGE_SIZE = 8;

export default function KnowledgePage() {
  const [page, setPage] = useState(1);
  const paged = MOCK_BASES.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);

  return (
    <div>
      <Flex justify="space-between" align="center" style={{ marginBottom: 16 }}>
        <div>
          <Typography.Title level={4} style={{ margin: 0 }}>
            知识库
          </Typography.Title>
          <Typography.Text type="secondary" style={{ fontSize: 13 }}>
            上传文档构建私有知识库，Agent 检索增强回答
          </Typography.Text>
        </div>
        <Button
          type="primary"
          icon={<PlusOutlined />}
          onClick={() => message.warning('演示环境未开启创建知识库')}
        >
          创建知识库
        </Button>
      </Flex>

      <Row gutter={[16, 16]}>
        {paged.map((kb) => (
          <Col key={kb.id} xs={24} sm={12} lg={8} xl={6}>
            <Card hoverable style={{ height: '100%' }} styles={{ body: { padding: 16 } }}>
              <Flex align="center" gap={8}>
                <BookOutlined style={{ color: '#4f46e5', fontSize: 16 }} />
                <span style={{ fontWeight: 600 }}>{kb.name}</span>
                <Tag color="success">已就绪</Tag>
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
                {kb.description}
              </p>
              <Flex justify="space-between" align="center">
                <span style={{ color: '#c0c4cc', fontSize: 12 }}>
                  <FileTextOutlined /> {kb.docs} 篇文档
                </span>
                <span style={{ color: '#c0c4cc', fontSize: 12 }}>{kb.updatedAt}</span>
              </Flex>
            </Card>
          </Col>
        ))}
      </Row>

      <Flex justify="center" style={{ marginTop: 20 }}>
        <Pagination
          size="small"
          current={page}
          pageSize={PAGE_SIZE}
          total={MOCK_BASES.length}
          showSizeChanger={false}
          onChange={setPage}
        />
      </Flex>
    </div>
  );
}
