import { Card, Empty, Tag } from 'antd';

export default function PlaceholderPage({
  title,
  description,
}: {
  title: string;
  description: string;
}) {
  return (
    <div className="placeholder-page">
      <Card>
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={
            <div>
              <h3 style={{ margin: '8px 0 4px' }}>{title}</h3>
              <p style={{ color: '#9ca3af' }}>{description}</p>
              <Tag color="purple">即将上线</Tag>
            </div>
          }
        />
      </Card>
    </div>
  );
}