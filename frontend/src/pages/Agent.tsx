import { useMemo, useState } from "react";
import {
  ApiOutlined,
  CopyOutlined,
  DeleteOutlined,
  LaptopOutlined,
  PlusOutlined,
  ReloadOutlined,
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert,
  App as AntApp,
  Button,
  Card,
  Empty,
  Image,
  Input,
  Radio,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import {
  agentScreenshotUrl,
  cancelAgentTask,
  createAgentTasks,
  listAgentDevices,
  listAgentTasks,
  revokeAgentDevice,
  startAgentPairing,
} from "../api/client";
import type { AgentDevice, AgentTask } from "../types";

const PLATFORM_OPTIONS = [
  { value: "zhaopin", label: "智联招聘" },
  { value: "boss", label: "BOSS直聘" },
  { value: "51job", label: "前程无忧" },
  { value: "liepin", label: "猎聘" },
];

const PLATFORM_LABEL: Record<string, string> = Object.fromEntries(PLATFORM_OPTIONS.map((item) => [item.value, item.label]));

const STATUS_META: Record<string, { text: string; color: string }> = {
  pending: { text: "等待本机助手", color: "default" },
  running: { text: "执行中", color: "processing" },
  needs_human: { text: "等待人工处理", color: "orange" },
  success: { text: "成功", color: "green" },
  failed: { text: "失败", color: "red" },
  cancelled: { text: "已取消", color: "default" },
};

type ParsedJob = { url?: string; title?: string; company?: string };

function parseJobLines(text: string): ParsedJob[] {
  return text
    .split(/\n+/)
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const parts = line.split("|").map((item) => item.trim());
      if (parts.length >= 3) return { url: parts[0], title: parts[1], company: parts[2] };
      if (parts.length === 2) {
        return /^https?:\/\//.test(parts[0]) ? { url: parts[0], title: parts[1], company: "" } : { url: "", title: parts[0], company: parts[1] };
      }
      return /^https?:\/\//.test(parts[0]) ? { url: parts[0], title: "", company: "" } : { title: parts[0], company: "" };
    });
}

export default function Agent() {
  const { message } = AntApp.useApp();
  const queryClient = useQueryClient();
  const [pairCode, setPairCode] = useState("");
  const [bindPlatform, setBindPlatform] = useState("");
  const [platform, setPlatform] = useState("zhaopin");
  const [action, setAction] = useState<"apply" | "search">("apply");
  const [jobLines, setJobLines] = useState("");
  const [keyword, setKeyword] = useState("");
  const [city, setCity] = useState("");

  const devicesQuery = useQuery({ queryKey: ["agent-devices"], queryFn: listAgentDevices, refetchInterval: 5000 });
  const tasksQuery = useQuery({ queryKey: ["agent-tasks"], queryFn: listAgentTasks, refetchInterval: 5000 });
  const devices: AgentDevice[] = devicesQuery.data?.data ?? [];
  const tasks: AgentTask[] = tasksQuery.data?.data ?? [];
  const onlineCount = devices.filter((item) => item.online && item.status === "active").length;

  const pairMutation = useMutation({
    mutationFn: () => startAgentPairing(),
    onSuccess: (result) => {
      setPairCode(result.data.code);
      message.success("配对码已生成，10 分钟内有效");
    },
    onError: (error: Error) => message.error(error.message || "生成配对码失败"),
  });

  const revokeMutation = useMutation({
    mutationFn: (deviceId: string) => revokeAgentDevice(deviceId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["agent-devices"] });
      message.success("已停用该设备");
    },
    onError: (error: Error) => message.error(error.message || "操作失败"),
  });

  const taskMutation = useMutation({
    mutationFn: () => {
      if (action === "apply") {
        const jobs = parseJobLines(jobLines);
        if (!jobs.length) throw new Error("请填写至少一个岗位链接或「岗位名 | 公司」");
        return createAgentTasks({ platform, action: "apply", jobs });
      }
      if (!keyword.trim()) throw new Error("请填写搜索关键词");
      return createAgentTasks({ platform, action: "search", keyword: keyword.trim(), city: city.trim() });
    },
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ["agent-tasks"] });
      const created = result.data.length;
      const skipped = result.skipped.length;
      if (created) message.success(`已创建 ${created} 个任务${skipped ? `，跳过重复 ${skipped} 个` : ""}`);
      else message.info(`任务均已存在，跳过重复 ${skipped} 个`);
      if (action === "apply") setJobLines("");
    },
    onError: (error: Error) => message.error(error.message || "创建任务失败"),
  });

  const cancelMutation = useMutation({
    mutationFn: (taskId: number) => cancelAgentTask(taskId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["agent-tasks"] });
      message.success("已取消任务");
    },
    onError: (error: Error) => message.error(error.message || "取消失败"),
  });

  const pairCommand = useMemo(() => {
    const origin = typeof window !== "undefined" ? window.location.origin : "";
    const platformArg = bindPlatform ? ` --platform ${bindPlatform}` : "";
    return `python agent/rpa_agent.py --server ${origin} --code ${pairCode}${platformArg}`;
  }, [pairCode, bindPlatform]);

  const copyCommand = async () => {
    try {
      await navigator.clipboard.writeText(pairCommand);
      message.success("命令已复制");
    } catch {
      message.warning("复制失败，请手动复制命令");
    }
  };

  const columns = [
    {
      title: "#",
      dataIndex: "id",
      width: 64,
    },
    {
      title: "平台 / 动作",
      width: 150,
      render: (_: unknown, task: AgentTask) => (
        <Space direction="vertical" size={2}>
          <Tag color="blue">{PLATFORM_LABEL[task.platform] ?? task.platform}</Tag>
          <Tag>{task.action === "search" ? "搜索" : "站内投递"}</Tag>
        </Space>
      ),
    },
    {
      title: "岗位 / 目标",
      render: (_: unknown, task: AgentTask) => (
        <Space direction="vertical" size={2}>
          <Typography.Text strong>{task.job_title || task.company || (task.action === "search" ? (String(task.payload?.keyword ?? "") || "搜索") : "未命名岗位")}</Typography.Text>
          {task.company && task.job_title && <Typography.Text type="secondary" style={{ fontSize: 12 }}>{task.company}</Typography.Text>}
          {task.job_url && (
            <Typography.Text copyable style={{ fontSize: 12 }} ellipsis={{ tooltip: task.job_url }}>
              {task.job_url}
            </Typography.Text>
          )}
        </Space>
      ),
    },
    {
      title: "状态",
      width: 150,
      render: (_: unknown, task: AgentTask) => {
        const meta = STATUS_META[task.status] ?? { text: task.status, color: "default" };
        return (
          <Space direction="vertical" size={4}>
            <Tag color={meta.color}>{meta.text}</Tag>
            {task.finished_at && <Typography.Text type="secondary" style={{ fontSize: 12 }}>{new Date(task.finished_at).toLocaleString()}</Typography.Text>}
          </Space>
        );
      },
    },
    {
      title: "回执",
      render: (_: unknown, task: AgentTask) => (
        <Space direction="vertical" size={6} style={{ maxWidth: 360 }}>
          <Typography.Text style={{ fontSize: 12 }}>{task.message || "—"}</Typography.Text>
          {task.result && (
            <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginBottom: 0 }} ellipsis={{ rows: 2, expandable: true, symbol: "展开" }} copyable={{ text: task.result }}>
              {task.result}
            </Typography.Paragraph>
          )}
          {task.screenshot === "1" && (
            <Image width={86} src={agentScreenshotUrl(task.id)} alt={`任务 ${task.id} 回执截图`} />
          )}
        </Space>
      ),
    },
    {
      title: "操作",
      width: 90,
      render: (_: unknown, task: AgentTask) =>
        ["pending", "needs_human"].includes(task.status) ? (
          <Button size="small" danger loading={cancelMutation.isPending} onClick={() => cancelMutation.mutate(task.id)}>
            取消
          </Button>
        ) : (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>—</Typography.Text>
        ),
    },
  ];

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h2>本机助手</h2>
          <p>线上负责任务队列与回执，本机助手用你自己的 Chrome 和登录态完成智联/BOSS 站内投递，登录态不上传。</p>
        </div>
        <Space>
          <Tag color={onlineCount > 0 ? "green" : "default"}>{onlineCount > 0 ? `${onlineCount} 台在线` : "无在线设备"}</Tag>
          <Tag color="blue">{tasksQuery.data?.stats?.pending ?? 0} 个待处理</Tag>
        </Space>
      </div>

      <Alert
        style={{ marginBottom: 14 }}
        type="info"
        showIcon
        message="离线时任务会自动排队"
        description="本机助手未运行时，任务保持「等待本机助手」状态，不丢数据；打开助手后自动领取执行。遇到登录失效或验证码会停在「等待人工处理」并在本机浏览器提示你处理。"
      />

      <div className="outreach-grid" style={{ marginBottom: 16 }}>
        <Card size="small" title={<span><LaptopOutlined /> 设备配对</span>}>
          <Space wrap style={{ marginBottom: 10 }}>
            <Select
              value={bindPlatform}
              onChange={setBindPlatform}
              style={{ width: 150 }}
              options={[{ value: "", label: "通用（不限平台）" }, ...PLATFORM_OPTIONS]}
            />
            <Button type="primary" icon={<PlusOutlined />} loading={pairMutation.isPending} onClick={() => pairMutation.mutate()}>
              生成配对码
            </Button>
          </Space>
          {pairCode ? (
            <>
              <Alert
                type="success"
                showIcon
                message={<span style={{ fontSize: 24, letterSpacing: 6, fontWeight: 700 }}>{pairCode}</span>}
                description="10 分钟内有效，仅能使用一次。在装有 Chrome 的电脑上运行下方命令完成配对。"
                style={{ marginBottom: 10 }}
              />
              <Typography.Paragraph copyable={{ text: pairCommand }} code style={{ fontSize: 12, whiteSpace: "pre-wrap" }}>
                {pairCommand}
              </Typography.Paragraph>
              <Button size="small" icon={<CopyOutlined />} onClick={copyCommand}>复制命令</Button>
              <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginTop: 10, marginBottom: 0 }}>
                本机助手首次安装：<code>pip install playwright &amp;&amp; playwright install chromium</code>；真实执行时请使用 <code>--platform zhaopin</code> 等参数绑定对应平台。
              </Typography.Paragraph>
            </>
          ) : (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              点击「生成配对码」，在本机运行 agent/rpa_agent.py 完成绑定。
            </Typography.Text>
          )}
        </Card>

        <Card
          size="small"
          title="已配对设备"
          extra={<Button size="small" icon={<ReloadOutlined />} onClick={() => { devicesQuery.refetch(); tasksQuery.refetch(); }}>刷新</Button>}
        >
          {devices.length === 0 ? (
            <Empty description="还没有设备" image={Empty.PRESENTED_IMAGE_SIMPLE} />
          ) : (
            <Space direction="vertical" style={{ width: "100%" }} size={10}>
              {devices.map((device) => (
                <div key={device.device_id} style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "center" }}>
                  <div>
                    <Space size={8} wrap>
                      <strong>{device.name || "本机助手"}</strong>
                      <Tag color={device.status === "active" ? (device.online ? "green" : "default") : "red"}>
                        {device.status !== "active" ? "已停用" : device.online ? "在线" : "离线"}
                      </Tag>
                      {device.platform && <Tag color="blue">{PLATFORM_LABEL[device.platform] ?? device.platform}</Tag>}
                    </Space>
                    <div style={{ fontSize: 12, color: "#64748b" }}>
                      {device.device_id} · 最近心跳：{device.last_seen ? new Date(device.last_seen).toLocaleString() : "—"}
                    </div>
                  </div>
                  {device.status === "active" && (
                    <Button size="small" danger icon={<DeleteOutlined />} loading={revokeMutation.isPending} onClick={() => revokeMutation.mutate(device.device_id)}>
                      停用
                    </Button>
                  )}
                </div>
              ))}
            </Space>
          )}
        </Card>
      </div>

      <Card size="small" title={<span><ApiOutlined /> 新建同步任务</span>} style={{ marginBottom: 16 }}>
        <Space direction="vertical" style={{ width: "100%" }} size={10}>
          <Space wrap>
            <Select value={platform} onChange={setPlatform} style={{ width: 150 }} options={PLATFORM_OPTIONS} />
            <Radio.Group value={action} onChange={(event) => setAction(event.target.value)}>
              <Radio.Button value="apply">站内投递</Radio.Button>
              <Radio.Button value="search">搜索岗位</Radio.Button>
            </Radio.Group>
          </Space>
          {action === "apply" ? (
            <>
              <Input.TextArea
                value={jobLines}
                onChange={(event) => setJobLines(event.target.value)}
                autoSize={{ minRows: 3, maxRows: 8 }}
                placeholder={"每行一个岗位，格式：链接 | 岗位名 | 公司（后两项可省略）\nhttps://www.zhaopin.com/job/xxxx | Java 后端开发 | 某公司\nJava 后端开发 | 某公司"}
              />
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                同一平台同一岗位只会投递一次（服务端幂等去重）；本机助手每次只处理一个任务，任务之间随机间隔 4–8 秒。
              </Typography.Text>
            </>
          ) : (
            <Space wrap>
              <Input value={keyword} onChange={(event) => setKeyword(event.target.value)} placeholder="搜索关键词，例如 Java 后端" style={{ width: 240 }} />
              <Input value={city} onChange={(event) => setCity(event.target.value)} placeholder="城市（可选）" style={{ width: 150 }} />
            </Space>
          )}
          <Button type="primary" icon={<PlusOutlined />} loading={taskMutation.isPending} onClick={() => taskMutation.mutate()}>
            加入任务队列
          </Button>
        </Space>
      </Card>

      <Card size="small" title={`任务与回执（${tasks.length}）`}>
        {tasks.length === 0 ? (
          <Empty description="还没有任务" image={Empty.PRESENTED_IMAGE_SIMPLE} />
        ) : (
          <Table
            rowKey="id"
            size="small"
            pagination={{ pageSize: 10, showSizeChanger: false }}
            columns={columns}
            dataSource={tasks}
            scroll={{ x: 1000 }}
          />
        )}
      </Card>
    </div>
  );
}
