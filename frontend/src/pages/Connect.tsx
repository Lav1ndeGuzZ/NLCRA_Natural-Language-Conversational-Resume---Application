import { useState } from "react";
import {
  ApiOutlined,
  CheckCircleOutlined,
  DisconnectOutlined,
  LinkOutlined,
  LockOutlined,
  MailOutlined,
  SafetyCertificateOutlined,
  ThunderboltOutlined,
} from "@ant-design/icons";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input, Space, Tabs, Tag, Typography } from "antd";
import { getHealth, getLiepinResume, verifyDeepseekKey } from "../api/client";
import { useSessionStore } from "../store/session";

type Basics = {
  name?: string;
  phone?: string;
  email?: string;
  city?: string;
};

function extractBasics(data: unknown): Basics {
  if (!data || typeof data !== "object") return {};
  const root = data as Record<string, unknown>;
  const candidate =
    (root.basics as Record<string, unknown> | undefined) ??
    (root.base as Record<string, unknown> | undefined) ??
    (root.data as Record<string, unknown> | undefined) ??
    root;
  return {
    name: typeof candidate.name === "string" ? candidate.name : undefined,
    phone: typeof candidate.phone === "string" ? candidate.phone : undefined,
    email: typeof candidate.email === "string" ? candidate.email : undefined,
    city: typeof candidate.city === "string" ? candidate.city : undefined,
  };
}

function maskKey(value: string): string {
  if (value.length <= 8) return "••••••••";
  return `${value.slice(0, 3)}••••${value.slice(-4)}`;
}

export default function Connect() {
  const { message } = AntApp.useApp();
  const { data: health } = useQuery({ queryKey: ["health"], queryFn: getHealth });

  const token = useSessionStore((state) => state.token);
  const setToken = useSessionStore((state) => state.setToken);
  const clearToken = useSessionStore((state) => state.clear);
  const deepseekKey = useSessionStore((state) => state.deepseekKey);
  const setDeepseekKey = useSessionStore((state) => state.setDeepseekKey);
  const qqEmail = useSessionStore((state) => state.qqEmail);
  const qqAuthCode = useSessionStore((state) => state.qqAuthCode);
  const setQqCredentials = useSessionStore((state) => state.setQqCredentials);

  const [tokenInput, setTokenInput] = useState("");
  const [basics, setBasics] = useState<Basics | null>(null);
  const [keyInput, setKeyInput] = useState("");
  const [emailInput, setEmailInput] = useState(qqEmail);
  const [authCodeInput, setAuthCodeInput] = useState(qqAuthCode);

  const liepinReady = Boolean(token);
  const deepseekReady = Boolean(deepseekKey) || Boolean(health?.deepseek_configured);
  const deepseekSource = deepseekKey
    ? "当前标签页已填写"
    : health?.deepseek_configured
      ? "服务端已配置"
      : "未配置（演示模式）";
  const qqReady = Boolean(qqEmail && qqAuthCode);

  const verifyMutation = useMutation({
    mutationFn: (value: string) => getLiepinResume(value),
    onSuccess: (result, value) => {
      setToken(value);
      setTokenInput("");
      const parsed = extractBasics(result.data as unknown);
      setBasics(parsed);
      message.success(`猎聘连接成功${parsed.name ? `，你好，${parsed.name}` : ""}`);
    },
    onError: (error: Error) => {
      message.error(error.message || "连接失败，请检查 token");
    },
  });

  const deepseekVerifyMutation = useMutation({
    mutationFn: (value: string) => verifyDeepseekKey(value),
    onSuccess: (result) => {
      message.success(`DeepSeek Key 可用（${result.model}）`);
    },
    onError: (error: Error) => {
      message.error(error.message || "验证失败，请检查 Key");
    },
  });

  const handleConnect = () => {
    const value = tokenInput.trim();
    if (!value) {
      message.warning("请先粘贴猎聘 token");
      return;
    }
    verifyMutation.mutate(value);
  };

  const handleVerify = () => {
    if (token) verifyMutation.mutate(token);
  };

  const handleDisconnect = () => {
    clearToken();
    setBasics(null);
    message.success("已断开猎聘连接，本地 token 已清除");
  };

  const saveDeepseekKey = () => {
    const value = keyInput.trim();
    if (!value) {
      message.warning("请先粘贴 DeepSeek API Key");
      return;
    }
    setDeepseekKey(value);
    setKeyInput("");
    message.success("DeepSeek Key 已保存到当前标签页");
  };

  const testDeepseekKey = () => {
    const value = keyInput.trim() || deepseekKey;
    if (!value) {
      message.warning("请先填写 DeepSeek API Key");
      return;
    }
    deepseekVerifyMutation.mutate(value);
  };

  const clearDeepseekKey = () => {
    setDeepseekKey("");
    setKeyInput("");
    message.success("已清除当前标签页的 DeepSeek Key");
  };

  const saveQq = () => {
    const email = emailInput.trim();
    const code = authCodeInput.trim();
    if (!email || !code) {
      message.warning("请填写 QQ 邮箱和授权码");
      return;
    }
    setQqCredentials(email, code);
    message.success("QQ 邮箱已保存到当前浏览器会话");
  };

  const clearQq = () => {
    setQqCredentials("", "");
    setEmailInput("");
    setAuthCodeInput("");
    message.success("已清除 QQ 邮箱配置");
  };

  const deepseekTab = (
    <div className="connect-grid">
      <div className="panel">
        <h3>
          <ThunderboltOutlined /> DeepSeek API Key
        </h3>
        <p className="panel-sub">
          填写你自己的 DeepSeek Key 后，对话抽取、简历分析与岗位匹配会走真实模型；不填则使用演示模式。Key 只保存在当前浏览器标签页的
          sessionStorage，按请求通过 <code>x-deepseek-key</code> 传给后端，不写入数据库与日志。
        </p>
        <div className="token-input">
          <Typography.Text strong style={{ fontSize: 12 }}>
            DeepSeek API Key
          </Typography.Text>
          <Input.Password
            size="large"
            placeholder="sk-..."
            value={keyInput}
            onChange={(event) => setKeyInput(event.target.value)}
            onPressEnter={saveDeepseekKey}
            autoComplete="off"
            iconRender={(visible) =>
              visible ? <LockOutlined /> : <LockOutlined style={{ opacity: 0.45 }} />
            }
            style={{ marginTop: 8 }}
          />
          <div className="token-actions">
            <Button type="primary" icon={<CheckCircleOutlined />} onClick={saveDeepseekKey}>
              保存 Key
            </Button>
            <Button
              icon={<ApiOutlined />}
              loading={deepseekVerifyMutation.isPending}
              onClick={testDeepseekKey}
            >
              测试连接
            </Button>
            {deepseekKey && (
              <Button danger icon={<DisconnectOutlined />} onClick={clearDeepseekKey}>
                清除 Key
              </Button>
            )}
          </div>
        </div>
      </div>

      <div className="panel">
        <h3>当前状态</h3>
        <p className="panel-sub">Key 是个人凭证，请只在可信环境使用。</p>
        <Space direction="vertical" size={12} style={{ width: "100%" }}>
          <Alert
            type={deepseekReady ? "success" : "info"}
            showIcon
            message={deepseekReady ? "DeepSeek 已配置" : "当前为演示模式"}
            description={`来源：${deepseekSource}${deepseekKey ? `（${maskKey(deepseekKey)}）` : ""}`}
          />
          <Alert
            type="info"
            showIcon
            icon={<SafetyCertificateOutlined />}
            message="Key 不落盘"
            description="后端只在该次请求内使用 Key，不写入服务端数据库，不记录到审计日志；关闭标签页后自动失效。"
          />
        </Space>
      </div>
    </div>
  );

  const liepinTab = (
    <div className="connect-grid">
      <div className="panel">
        <h3>三步完成连接</h3>
        <p className="panel-sub">
          我们不保存你的猎聘密码。token 只存在当前浏览器标签页的 sessionStorage 中，关闭标签页即失效。
        </p>

        <div className="instruction-list">
          <div className="instruction">
            <div className="instruction-num">1</div>
            <div>
              <strong>打开猎聘授权页</strong>
              <span>在猎聘网页登录，点击「立即生成凭证」。</span>
              <div style={{ marginTop: 8 }}>
                <Button
                  type="primary"
                  ghost
                  icon={<LinkOutlined />}
                  href="https://www.liepin.com/mcp/auth"
                  target="_blank"
                  rel="noreferrer"
                >
                  打开猎聘授权页
                </Button>
              </div>
            </div>
          </div>
          <div className="instruction">
            <div className="instruction-num">2</div>
            <div>
              <strong>复制 token</strong>
              <span>token 形如一段长字符串；有效期 90 天，重置后旧 token 立即失效。</span>
            </div>
          </div>
          <div className="instruction">
            <div className="instruction-num">3</div>
            <div>
              <strong>粘贴并验证</strong>
              <span>验证成功后即可进入职位搜索与简历同步。</span>
            </div>
          </div>
        </div>

        <div className="token-input">
          <Typography.Text strong style={{ fontSize: 12 }}>
            猎聘 token
          </Typography.Text>
          <Input.Password
            size="large"
            placeholder="粘贴 x-user-token"
            value={tokenInput}
            onChange={(event) => setTokenInput(event.target.value)}
            onPressEnter={handleConnect}
            autoComplete="off"
            iconRender={(visible) =>
              visible ? <LockOutlined /> : <LockOutlined style={{ opacity: 0.45 }} />
            }
            style={{ marginTop: 8 }}
          />
          <div className="token-actions">
            <Button
              type="primary"
              loading={verifyMutation.isPending}
              onClick={handleConnect}
              icon={<LinkOutlined />}
            >
              验证并连接
            </Button>
            {token && (
              <Button icon={<CheckCircleOutlined />} onClick={handleVerify}>
                重新验证
              </Button>
            )}
            {token && (
              <Button danger icon={<DisconnectOutlined />} onClick={handleDisconnect}>
                断开连接
              </Button>
            )}
          </div>
        </div>
      </div>

      <div className="panel">
        <h3>连接状态</h3>
        <p className="panel-sub">token 是账号级凭证，请只在可信环境使用。</p>

        {token ? (
          <Space direction="vertical" size={12} style={{ width: "100%" }}>
            <Alert
              type="success"
              showIcon
              message="猎聘已连接"
              description={
                basics?.name
                  ? `已读取到简历：${basics.name}${basics.city ? ` · ${basics.city}` : ""}`
                  : "token 已保存在当前标签页；可到「简历中心」读取猎聘简历。"
              }
            />
            {(basics?.phone || basics?.email) && (
              <div>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  联系方式
                </Typography.Text>
                <div style={{ fontSize: 13, marginTop: 4 }}>
                  {[basics.phone, basics.email].filter(Boolean).join(" · ")}
                </div>
              </div>
            )}
            <Alert
              type="info"
              showIcon
              icon={<SafetyCertificateOutlined />}
              message="Token 不会写入服务端数据库"
              description="后端只做逐请求转发，不持久化 token，也不记录 token 日志。关闭标签页后需重新粘贴。"
            />
          </Space>
        ) : (
          <div className="empty-state">
            <LockOutlined style={{ fontSize: 30, color: "#cbd5e1" }} />
            <div style={{ marginTop: 10 }}>还没有连接猎聘</div>
            <div style={{ fontSize: 12, marginTop: 4 }}>
              按左侧步骤生成 token 后粘贴到输入框。
            </div>
          </div>
        )}

        <Alert
          style={{ marginTop: 16 }}
          type="warning"
          showIcon
          message="使用边界"
          description="当前猎聘 Agent API 只支持搜索、查看、完善简历与投递；投递状态需回猎聘 App 查看。工具不做服务端自动投递。"
        />
      </div>
    </div>
  );

  const qqTab = (
    <div className="connect-grid">
      <div className="panel">
        <h3>
          <MailOutlined /> QQ 邮箱
        </h3>
        <p className="panel-sub">
          用于投递邮件发送与收件箱回信同步。请先在 QQ 邮箱网页版设置中开启 SMTP/IMAP 并生成授权码，不要填 QQ 登录密码。
        </p>
        <Space direction="vertical" style={{ width: "100%" }} size={12}>
          <div className="token-input">
            <Typography.Text strong style={{ fontSize: 12 }}>
              QQ 邮箱
            </Typography.Text>
            <Input
              size="large"
              value={emailInput}
              onChange={(e) => setEmailInput(e.target.value)}
              placeholder="例如 123456@qq.com"
              autoComplete="off"
              style={{ marginTop: 8 }}
            />
          </div>
          <div className="token-input">
            <Typography.Text strong style={{ fontSize: 12 }}>
              SMTP/IMAP 授权码
            </Typography.Text>
            <Input.Password
              size="large"
              value={authCodeInput}
              onChange={(e) => setAuthCodeInput(e.target.value)}
              placeholder="QQ 邮箱授权码"
              autoComplete="off"
              iconRender={(visible) =>
                visible ? <LockOutlined /> : <LockOutlined style={{ opacity: 0.45 }} />
              }
              style={{ marginTop: 8 }}
            />
          </div>
          <div className="token-actions">
            <Button type="primary" icon={<CheckCircleOutlined />} onClick={saveQq}>
              保存连接
            </Button>
            {qqReady && (
              <Button danger icon={<DisconnectOutlined />} onClick={clearQq}>
                清除配置
              </Button>
            )}
          </div>
        </Space>
      </div>

      <div className="panel">
        <h3>当前状态</h3>
        <p className="panel-sub">授权码只保存在当前浏览器标签页的 sessionStorage，不写入后端数据库。</p>
        <Space direction="vertical" size={12} style={{ width: "100%" }}>
          <Alert
            type={qqReady ? "success" : "info"}
            showIcon
            message={qqReady ? "QQ 邮箱已配置" : "QQ 邮箱未配置"}
            description={
              qqReady
                ? `当前账号：${qqEmail}`
                : "保存后即可在「投递中心」发送邮件并同步回信。"
            }
          />
          <Alert
            type="info"
            showIcon
            icon={<SafetyCertificateOutlined />}
            message="凭证不落盘"
            description="发信与收信时通过请求头逐次传递邮箱与授权码，后端不持久化、不写日志；关闭标签页后需重新填写。"
          />
        </Space>
      </div>
    </div>
  );

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h2>连接配置</h2>
          <p>
            DeepSeek、猎聘、QQ 邮箱三类凭证统一在这里配置。全部只存在当前浏览器标签页（sessionStorage），按请求传给后端，不写入服务端数据库。
          </p>
        </div>
        <Space wrap>
          <Tag color={deepseekReady ? "blue" : "default"}>
            DeepSeek {deepseekReady ? "已配置" : "演示模式"}
          </Tag>
          <Tag color={liepinReady ? "green" : "default"}>{liepinReady ? "猎聘已连接" : "猎聘未连接"}</Tag>
          <Tag color={qqReady ? "green" : "default"}>{qqReady ? "QQ 已配置" : "QQ 未配置"}</Tag>
        </Space>
      </div>

      <Tabs
        defaultActiveKey={deepseekReady || !liepinReady ? "deepseek" : "liepin"}
        items={[
          {
            key: "deepseek",
            label: (
              <span>
                <ThunderboltOutlined /> DeepSeek
              </span>
            ),
            children: deepseekTab,
          },
          {
            key: "liepin",
            label: (
              <span>
                <LinkOutlined /> 猎聘
              </span>
            ),
            children: liepinTab,
          },
          {
            key: "qq",
            label: (
              <span>
                <MailOutlined /> QQ 邮箱
              </span>
            ),
            children: qqTab,
          },
        ]}
      />
    </div>
  );
}
