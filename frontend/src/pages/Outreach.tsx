import { useEffect, useMemo, useState } from "react";
import {
  CloudDownloadOutlined,
  GlobalOutlined,
  InboxOutlined,
  MailOutlined,
  SendOutlined,
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Alert,
  App as AntApp,
  Button,
  Card,
  Empty,
  Input,
  InputNumber,
  Select,
  Space,
  Tabs,
  Tag,
  Typography,
} from "antd";
import { Link, useLocation } from "react-router-dom";
import {
  crawlBatchOfficial,
  crawlOfficialJobs,
  discoverCompanySites,
  draftEmail,
  getDemoResume,
  getReminders,
  getSavedResume,
  importOfficialText,
  listEmailReplies,
  listOfficialJobs,
  markRepliesRead,
  sendEmail,
  syncEmailReplies,
} from "../api/client";
import { useSessionStore } from "../store/session";
import type { CompanySite, EmailReply, OfficialJob, Reminder, ResumeData } from "../types";

type IncomingJob = {
  id?: number;
  title?: string;
  company?: string;
  city?: string;
  salary?: string;
  email?: string;
  contactEmail?: string;
  url?: string;
  source?: string;
};

const SOURCE_LABEL: Record<string, string> = {
  zhaopin: "智联招聘",
  boss: "BOSS直聘",
  "51job": "前程无忧",
  liepin: "猎聘",
  lagou: "拉勾",
  shixiseng: "实习僧",
  yingjiesheng: "应届生",
  nowcoder: "牛客",
  campus: "高校就业网",
  official: "企业官网",
  manual: "手动粘贴",
  email: "邮件",
};

const sourceLabel = (value?: string) => SOURCE_LABEL[value ?? ""] ?? value ?? "其他";

const CATEGORY_LABEL: Record<string, { text: string; color: string }> = {
  interview: { text: "面试邀请", color: "green" },
  offer: { text: "录用/Offer", color: "blue" },
  rejected: { text: "未通过", color: "red" },
  viewed: { text: "已查看", color: "cyan" },
  unknown: { text: "其他回信", color: "default" },
};

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

export default function Outreach() {
  const { message } = AntApp.useApp();
  const queryClient = useQueryClient();
  const location = useLocation();
  const incoming = (location.state as { job?: IncomingJob } | null)?.job;
  const qqEmail = useSessionStore((state) => state.qqEmail);
  const recentCompanies = useSessionStore((state) => state.recentCompanies);
  const resumeDraft = useSessionStore((state) => state.resumeDraft);
  const qqAuthCode = useSessionStore((state) => state.qqAuthCode);
  const [to, setTo] = useState(incoming?.email ?? incoming?.contactEmail ?? "");
  const [company, setCompany] = useState(incoming?.company ?? "");
  const [title, setTitle] = useState(incoming?.title ?? "");
  const [jdUrl, setJdUrl] = useState(incoming?.url ?? "");
  const [jobId, setJobId] = useState(incoming?.id ?? 0);
  const [jobSource, setJobSource] = useState(incoming?.source ?? "email");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [templateId, setTemplateId] = useState("classic");

  const [officialUrl, setOfficialUrl] = useState("");
  const [officialCompany, setOfficialCompany] = useState("");
  const [officialKeyword, setOfficialKeyword] = useState("");
  const [maxJobs, setMaxJobs] = useState(8);
  const [discoverKeyword, setDiscoverKeyword] = useState("");
  const [discoverCity, setDiscoverCity] = useState("");
  const [companySites, setCompanySites] = useState<CompanySite[]>([]);
  const [batchUrls, setBatchUrls] = useState("");
  const [batchKeyword, setBatchKeyword] = useState("");
  const [batchErrors, setBatchErrors] = useState<{ url: string; error: string }[]>([]);
  const [jdText, setJdText] = useState("");
  const [jdTitle, setJdTitle] = useState("");
  const [jdCompany, setJdCompany] = useState("");
  const [jdSource, setJdSource] = useState("manual");

  const savedQuery = useQuery({ queryKey: ["saved-resume"], queryFn: getSavedResume, staleTime: Infinity });
  const demoQuery = useQuery({ queryKey: ["demo-resume"], queryFn: getDemoResume });
  const repliesQuery = useQuery({ queryKey: ["email-replies"], queryFn: listEmailReplies });
  const officialQuery = useQuery({ queryKey: ["official-jobs"], queryFn: listOfficialJobs });
  const remindersQuery = useQuery({ queryKey: ["reminders"], queryFn: getReminders, refetchInterval: 60000 });

  const resume = useMemo<ResumeData | null>(() => {
    return (savedQuery.data?.data ?? resumeDraft ?? demoQuery.data?.data ?? null) as ResumeData | null;
  }, [savedQuery.data, resumeDraft, demoQuery.data]);

  useEffect(() => {
    if (incoming) {
      setTo(incoming.email ?? incoming.contactEmail ?? "");
      setCompany(incoming.company ?? "");
      setTitle(incoming.title ?? "");
      setJdUrl(incoming.url ?? "");
      setJobId(incoming.id ?? 0);
      setJobSource(incoming.source ?? "email");
    }
  }, [incoming]);

  useEffect(() => {
    const want = asRecord(resume?.jobWant);
    const target = String(want.jobtitle ?? "").trim();
    const city = String(want.city ?? "").trim();
    setDiscoverKeyword((value) => value || target);
    setDiscoverCity((value) => value || city);
  }, [resume]);

  const currentJob = () => ({
    job_id: jobId,
    job_kind: "email",
    title,
    company,
    city: incoming?.city ?? "",
    salary: incoming?.salary ?? "",
    email: to,
    url: jdUrl,
    source: jobSource,
  });

  const draftMutation = useMutation({
    mutationFn: () => {
      if (!resume) throw new Error("请先在「简历中心」保存一份简历");
      return draftEmail(resume, currentJob());
    },
    onSuccess: (result) => {
      setSubject(result.data.subject);
      setBody(result.data.body);
      if (!to && result.data.to) setTo(result.data.to);
      message.success("已生成匹配说明，可修改后发送");
    },
    onError: (error: Error) => message.error(error.message || "生成失败"),
  });

  const sendMutation = useMutation({
    mutationFn: () => {
      if (!resume) throw new Error("请先在「简历中心」保存一份简历");
      if (!qqEmail || !qqAuthCode) throw new Error("请先到「连接配置」填写 QQ 邮箱和授权码");
      if (!to) throw new Error("请填写招聘邮箱");
      if (!subject.trim() || !body.trim()) throw new Error("请先生成或填写邮件内容");
      return sendEmail({ to, subject, body, resume, job: currentJob(), template_id: templateId });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["applications"] });
      queryClient.invalidateQueries({ queryKey: ["reminders"] });
      message.success("邮件已发送，并写入投递记录");
    },
    onError: (error: Error) => message.error(error.message || "发送失败"),
  });

  const discoverMutation = useMutation({
    mutationFn: () =>
      discoverCompanySites({
        keyword: discoverKeyword,
        city: discoverCity,
        companies: recentCompanies.slice(0, 6),
        limit: 8,
      }),
    onSuccess: (result) => {
      setCompanySites(result.data);
      if (result.data.length === 0) {
        message.info("没有找到匹配的企业招聘站，试试输入公司名或官网 URL");
      } else {
        message.success(`找到 ${result.data.length} 个候选企业站点`);
      }
    },
    onError: (error: Error) => message.error(error.message || "搜索企业官网失败"),
  });

  const crawlMutation = useMutation({
    mutationFn: (target?: { url?: string; company?: string; keyword?: string }) =>
      crawlOfficialJobs({
        url: target?.url ?? officialUrl,
        company: target?.company ?? officialCompany,
        keyword: target?.keyword ?? officialKeyword,
        max_jobs: maxJobs,
      }),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ["official-jobs"] });
      message.success(`抓到 ${result.total} 个官网职位`);
    },
    onError: (error: Error) => message.error(error.message || "抓取失败"),
  });

  const batchMutation = useMutation({
    mutationFn: () => {
      const urls = batchUrls
        .split(/\n+/)
        .map((item) => item.trim())
        .filter(Boolean);
      if (!urls.length) throw new Error("请每行粘贴一个公开职位或招聘页链接");
      return crawlBatchOfficial({ urls, keyword: batchKeyword.trim(), max_jobs: maxJobs });
    },
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ["official-jobs"] });
      setBatchErrors(result.errors);
      const src = result.sources.map(sourceLabel).join("、");
      message.success(`采集完成：${result.total} 个岗位${src ? `（来源：${src}）` : ""}`);
      if (result.errors.length) {
        message.warning(`${result.errors.length} 个链接抓取失败，可改用下方“粘贴 JD 文本”导入`);
      }
    },
    onError: (error: Error) => message.error(error.message || "批量采集失败"),
  });

  const importMutation = useMutation({
    mutationFn: () => {
      const text = jdText.trim();
      if (!text) throw new Error("请粘贴职位描述文本");
      return importOfficialText({
        text,
        title: jdTitle.trim(),
        company: jdCompany.trim(),
        source: jdSource,
      });
    },
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ["official-jobs"] });
      if (result.data.email) {
        message.success(`已导入岗位并识别到投递邮箱：${result.data.email}`);
      } else {
        message.warning("已导入岗位，但文本中未识别到邮箱，可手动补填");
      }
      setJdText("");
      setJdTitle("");
      setJdCompany("");
    },
    onError: (error: Error) => message.error(error.message || "文本导入失败"),
  });

  const markReadMutation = useMutation({
    mutationFn: () => markRepliesRead(),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ["email-replies"] });
      queryClient.invalidateQueries({ queryKey: ["reminders"] });
      message.success(`已标记 ${result.updated} 封回信为已读`);
    },
    onError: (error: Error) => message.error(error.message || "标记失败"),
  });

  const syncMutation = useMutation({
    mutationFn: () => {
      if (!qqEmail || !qqAuthCode) throw new Error("请先到「连接配置」填写 QQ 邮箱和授权码");
      return syncEmailReplies();
    },
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ["applications"] });
      queryClient.invalidateQueries({ queryKey: ["email-replies"] });
      queryClient.invalidateQueries({ queryKey: ["reminders"] });
      message.success(`同步完成：新增 ${result.data.inserted} 封，更新 ${result.data.updated} 条投递状态`);
    },
    onError: (error: Error) => message.error(error.message || "同步失败"),
  });

  const pickOfficialJob = (job: OfficialJob) => {
    setTo(job.email ?? "");
    setCompany(job.company);
    setTitle(job.title);
    setJdUrl(job.url);
    setOfficialUrl(job.url);
    setJobId(job.id);
    setJobSource(job.source || "official");
    message.success("已填入邮件投递，请生成匹配说明");
  };

  const replies: EmailReply[] = repliesQuery.data?.data ?? [];
  const reminders: Reminder[] = remindersQuery.data?.data ?? [];
  const officialJobs: OfficialJob[] = officialQuery.data?.data ?? [];

  const emailTab = (
    <div className="outreach-grid">
      <Card title="QQ 邮箱连接器" size="small">
        <Alert
          type={qqEmail && qqAuthCode ? "success" : "warning"}
          showIcon
          style={{ marginBottom: 12 }}
          message={qqEmail && qqAuthCode ? "QQ 邮箱已配置" : "尚未配置 QQ 邮箱"}
          description={
            qqEmail && qqAuthCode
              ? `当前账号：${qqEmail}；发信与收信通过请求头逐次传递凭证，不写入后端数据库。`
              : "请先到左侧「连接配置」的 QQ 邮箱标签页填写邮箱与 SMTP/IMAP 授权码。"
          }
        />
        <Space direction="vertical" style={{ width: "100%" }} size={10}>
          <Link to="/connect">
            <Button type="primary" ghost>
              前往连接配置
            </Button>
          </Link>
          <Button
            icon={<CloudDownloadOutlined />}
            loading={syncMutation.isPending}
            onClick={() => syncMutation.mutate()}
          >
            同步收件箱回信
          </Button>
        </Space>
      </Card>

      <Card title="邮件投递" size="small">
        <Space direction="vertical" style={{ width: "100%" }} size={10}>
          <Input value={to} onChange={(e) => setTo(e.target.value)} placeholder="招聘邮箱（猎聘未返回时可手动填写）" />
          <Space.Compact style={{ width: "100%" }}>
            <Input value={company} onChange={(e) => setCompany(e.target.value)} placeholder="公司" />
            <Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="岗位" />
          </Space.Compact>
          <Input value={jdUrl} onChange={(e) => setJdUrl(e.target.value)} placeholder="岗位链接（可选）" />
          <Select
            value={templateId}
            onChange={setTemplateId}
            options={[
              { value: "classic", label: "经典单栏" },
              { value: "modern", label: "现代蓝线" },
              { value: "compact", label: "紧凑一页" },
              { value: "executive", label: "稳重深色" },
            ]}
          />
          <Button
            icon={<MailOutlined />}
            loading={draftMutation.isPending}
            onClick={() => draftMutation.mutate()}
          >
            生成匹配说明
          </Button>
          <Input value={subject} onChange={(e) => setSubject(e.target.value)} placeholder="邮件主题" />
          <Input.TextArea
            value={body}
            onChange={(e) => setBody(e.target.value)}
            autoSize={{ minRows: 10, maxRows: 18 }}
            placeholder="邮件正文（抬头、匹配说明、正文、落款）"
          />
          <Button
            type="primary"
            icon={<SendOutlined />}
            loading={sendMutation.isPending}
            onClick={() => sendMutation.mutate()}
          >
            发送邮件 + 简历附件
          </Button>
        </Space>
      </Card>
    </div>
  );

  const officialTab = (
    <div>
      <Card size="small" title="多来源岗位采集（邮箱渠道）" style={{ marginBottom: 14 }}>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          每行一个公开链接，自动识别来源（智联 / BOSS / 前程无忧 / 猎聘 / 高校就业网 / 企业官网），并从职位描述中优先提取“简历投递邮箱”。
        </Typography.Text>
        <Input.TextArea
          value={batchUrls}
          onChange={(e) => setBatchUrls(e.target.value)}
          autoSize={{ minRows: 3, maxRows: 6 }}
          style={{ marginTop: 8 }}
          placeholder={"https://www.zhaopin.com/job/xxxx\nhttps://www.zhipin.com/job_detail/xxxx\nhttps://careers.example.com/jobs/123"}
        />
        <Space wrap style={{ marginTop: 10 }}>
          <Input
            value={batchKeyword}
            onChange={(e) => setBatchKeyword(e.target.value)}
            placeholder="关键词（可选，官网列表页筛选）"
            style={{ width: 220 }}
          />
          <InputNumber min={1} max={12} value={maxJobs} onChange={(value) => setMaxJobs(value ?? 8)} addonBefore="每个链接最多" />
          <Button type="primary" icon={<GlobalOutlined />} loading={batchMutation.isPending} onClick={() => batchMutation.mutate()}>
            批量采集并提取邮箱
          </Button>
        </Space>
        {batchErrors.length > 0 && (
          <Alert
            style={{ marginTop: 10 }}
            type="warning"
            showIcon
            message="部分链接抓取失败"
            description={batchErrors.map((item) => `${item.url}：${item.error}`).join("；").slice(0, 300)}
          />
        )}
        <div style={{ marginTop: 14 }}>
          <Typography.Text strong style={{ fontSize: 13 }}>或粘贴 JD 文本导入（App 内复制的职位描述）</Typography.Text>
          <Input.TextArea
            value={jdText}
            onChange={(e) => setJdText(e.target.value)}
            autoSize={{ minRows: 3, maxRows: 8 }}
            style={{ marginTop: 8 }}
            placeholder="粘贴职位描述全文，包含“简历投递至 hr@xxx.com”等邮箱信息即可自动识别"
          />
          <Space wrap style={{ marginTop: 10 }}>
            <Input value={jdTitle} onChange={(e) => setJdTitle(e.target.value)} placeholder="岗位名（可选）" style={{ width: 180 }} />
            <Input value={jdCompany} onChange={(e) => setJdCompany(e.target.value)} placeholder="公司名（可选）" style={{ width: 180 }} />
            <Select
              value={jdSource}
              onChange={setJdSource}
              style={{ width: 150 }}
              options={[
                { value: "manual", label: "手动粘贴" },
                { value: "zhaopin", label: "智联招聘" },
                { value: "boss", label: "BOSS直聘" },
                { value: "51job", label: "前程无忧" },
                { value: "liepin", label: "猎聘" },
                { value: "campus", label: "高校就业网" },
                { value: "official", label: "企业官网" },
              ]}
            />
            <Button icon={<MailOutlined />} loading={importMutation.isPending} onClick={() => importMutation.mutate()}>
              导入并提取邮箱
            </Button>
          </Space>
        </div>
      </Card>

      <Card
        size="small"
        title="按求职意向找企业官网"
        style={{ marginBottom: 14 }}
      >
        <Space wrap style={{ marginBottom: 10 }}>
          <Input
            value={discoverKeyword}
            onChange={(e) => setDiscoverKeyword(e.target.value)}
            placeholder="岗位/公司关键词，例如 产品经理、联想"
            style={{ width: 260 }}
          />
          <Input
            value={discoverCity}
            onChange={(e) => setDiscoverCity(e.target.value)}
            placeholder="城市（可选）"
            style={{ width: 130 }}
          />
          <Button
            type="primary"
            icon={<GlobalOutlined />}
            loading={discoverMutation.isPending}
            onClick={() => discoverMutation.mutate()}
          >
            搜索企业招聘官网
          </Button>
        </Space>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {recentCompanies.length > 0
            ? `优先使用最近职位搜索到的 ${Math.min(recentCompanies.length, 6)} 家公司：${recentCompanies.slice(0, 6).join("、")}`
            : "会按关键词搜索公开企业官网；如果刚从职位搜索过来，会优先使用职位里的公司名单。"}
        </Typography.Text>
        {companySites.length > 0 && (
          <div className="outreach-job-grid" style={{ marginTop: 12 }}>
            {companySites.map((site) => (
              <Card
                key={site.domain}
                size="small"
                title={site.company || site.domain}
                extra={<Tag>{site.domain}</Tag>}
              >
                <Typography.Paragraph ellipsis={{ rows: 2 }} style={{ fontSize: 12, color: "#475569" }}>
                  {site.title}
                </Typography.Paragraph>
                <Space wrap>
                  <Button
                    size="small"
                    type="primary"
                    loading={crawlMutation.isPending}
                    onClick={() => {
                      setOfficialUrl(site.url);
                      setOfficialCompany(site.company);
                      crawlMutation.mutate({ url: site.url, company: site.company, keyword: discoverKeyword });
                    }}
                  >
                    抓取该站职位
                  </Button>
                  <Button size="small" href={site.url} target="_blank">打开网站</Button>
                </Space>
              </Card>
            ))}
          </div>
        )}
      </Card>

      <Alert
        type="warning"
        showIcon
        style={{ marginBottom: 14 }}
        message="官网渠道会实时抓取公开页面，可能受反爬、JS 渲染影响。"
        description="建议填职位列表页或具体职位页；抓取结果里的邮箱可能为空，需要回到职位页确认或手动补填。"
      />
      <Space wrap style={{ marginBottom: 14 }}>
        <Input
          value={officialUrl}
          onChange={(e) => setOfficialUrl(e.target.value)}
          placeholder="公司官网招聘页 URL"
          style={{ width: 380 }}
        />
        <Input value={officialCompany} onChange={(e) => setOfficialCompany(e.target.value)} placeholder="公司名（可选）" style={{ width: 180 }} />
        <Input value={officialKeyword} onChange={(e) => setOfficialKeyword(e.target.value)} placeholder="关键词（可选）" style={{ width: 160 }} />
        <InputNumber min={1} max={12} value={maxJobs} onChange={(value) => setMaxJobs(value ?? 8)} addonBefore="最多" />
        <Button
          type="primary"
          icon={<GlobalOutlined />}
          loading={crawlMutation.isPending}
          onClick={() => crawlMutation.mutate()}
        >
          抓取官网职位
        </Button>
      </Space>
      {officialJobs.length === 0 ? (
        <Card><Empty description="还没有官网职位，输入招聘页 URL 后抓取" /></Card>
      ) : (
        <div className="outreach-job-grid">
          {officialJobs.map((job) => (
            <Card
              key={job.id}
              size="small"
              title={job.title || "未命名职位"}
              extra={<Tag color="blue">{sourceLabel(job.source)}</Tag>}
            >
              <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
                {job.company || "未知公司"} · {job.city || "地点未知"} · {job.salary || "薪资面议"}
              </Typography.Paragraph>
              <Typography.Paragraph ellipsis={{ rows: 3 }} style={{ fontSize: 12 }}>
                {job.description || "暂无职位描述"}
              </Typography.Paragraph>
              <Space wrap>
                <Tag color={job.email ? "green" : "gold"}>
                  {job.email ? `${job.email}${job.email_source === "content" ? "（正文识别）" : ""}` : "未找到邮箱"}
                </Tag>
                <Button size="small" onClick={() => pickOfficialJob(job)}>填入邮件投递</Button>
                {job.url && <Button size="small" href={job.url} target="_blank">打开职位页</Button>}
              </Space>
            </Card>
          ))}
        </div>
      )}
    </div>
  );

  const inboxTab = (
    <div className="outreach-grid">
      <Card
        title={`收件箱回信（${replies.length}）`}
        size="small"
        extra={<Button size="small" loading={markReadMutation.isPending} onClick={() => markReadMutation.mutate()}>全部已读</Button>}
      >
        {replies.length === 0 ? (
          <Empty description="还没有同步到回信" />
        ) : (
          <div className="reply-list">
            {replies.map((reply) => {
              const meta = CATEGORY_LABEL[reply.category] ?? CATEGORY_LABEL.unknown;
              return (
                <div key={reply.id} className="reply-item">
                  <Space wrap>
                    <Tag color={meta.color}>{meta.text}</Tag>
                    {!reply.is_read && <Tag color="red">未读</Tag>}
                    <strong>{reply.subject || "(无主题)"}</strong>
                  </Space>
                  <div style={{ fontSize: 12, color: "#64748b", marginTop: 4 }}>
                    {reply.from_addr} · {reply.received_at ? new Date(reply.received_at).toLocaleString() : "时间未知"}
                  </div>
                  <div style={{ fontSize: 12, color: "#475569", marginTop: 4 }}>{reply.snippet}</div>
                </div>
              );
            })}
          </div>
        )}
      </Card>
      <Card title={`主动提醒（${reminders.length}）`} size="small">
        {reminders.length === 0 ? (
          <Empty description="暂无到期提醒" />
        ) : (
          <div className="reply-list">
            {reminders.map((item) => (
              <div key={`${item.kind ?? "followup"}-${item.email_reply_id ?? item.application_id}`} className="reply-item">
                <Tag color={item.level >= 14 ? "red" : item.level >= 7 ? "orange" : "gold"}>
                  已 {item.days_since} 天
                </Tag>
                <strong>{item.company} · {item.title}</strong>
                <div style={{ fontSize: 12, color: "#64748b", marginTop: 4 }}>{item.message}</div>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h2>投递中心</h2>
          <p>多来源岗位采集与邮箱提取、QQ 邮箱自动发信、回信解析与投递状态闭环。</p>
        </div>
        <Space wrap>
          <Tag color={qqEmail ? "green" : "default"}>{qqEmail ? "QQ 已配置" : "QQ 未配置"}</Tag>
          <Tag color="blue">{reminders.length} 条提醒</Tag>
        </Space>
      </div>

      {!resume && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 14 }}
          message="暂无可用简历"
          description="请先到「简历中心」保存一份简历，邮件会自动附带 DOCX + PDF 附件。"
        />
      )}

      <Tabs
        items={[
          { key: "email", label: <span><MailOutlined /> 邮件投递</span>, children: emailTab },
          { key: "official", label: <span><GlobalOutlined /> 官网渠道</span>, children: officialTab },
          { key: "inbox", label: <span><InboxOutlined /> 回信与提醒</span>, children: inboxTab },
        ]}
      />
    </div>
  );
}
