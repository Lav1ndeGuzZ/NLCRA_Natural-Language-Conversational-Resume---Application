import { useEffect, useMemo } from "react";
import {
  ApiOutlined,
  DashboardOutlined,
  FileTextOutlined,
  KeyOutlined,
  LinkOutlined,
  MailOutlined,
  MessageOutlined,
  RobotOutlined,
  SearchOutlined,
  SettingOutlined,
} from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Layout, Menu, Space, Tag, Typography } from "antd";
import { Link, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { getHealth, syncEmailReplies } from "./api/client";
import { useSessionStore } from "./store/session";
import Dashboard from "./pages/Dashboard";
import Connect from "./pages/Connect";
import Jobs from "./pages/Jobs";
import Resume from "./pages/Resume";
import Chat from "./pages/Chat";
import Settings from "./pages/Settings";
import Outreach from "./pages/Outreach";
import Agent from "./pages/Agent";

const { Header, Sider, Content, Footer } = Layout;

const menuItems = [
  { key: "/", icon: <DashboardOutlined />, label: "工作台" },
  { key: "/connect", icon: <KeyOutlined />, label: "连接配置" },
  { key: "/jobs", icon: <SearchOutlined />, label: "职位搜索" },
  { key: "/outreach", icon: <MailOutlined />, label: "投递中心" },
  { key: "/agent", icon: <RobotOutlined />, label: "本机助手" },
  { key: "/resume", icon: <FileTextOutlined />, label: "简历中心" },
  { key: "/chat", icon: <MessageOutlined />, label: "对话助手" },
  { key: "/settings", icon: <SettingOutlined />, label: "设置" },
];

const pageTitles: Record<string, string> = {
  "/": "工作台",
  "/connect": "连接配置",
  "/jobs": "职位搜索",
  "/outreach": "投递中心",
  "/agent": "本机助手",
  "/resume": "简历中心",
  "/chat": "对话助手",
  "/settings": "设置",
};

export default function App() {
  const location = useLocation();
  const navigate = useNavigate();
  const token = useSessionStore((state) => state.token);
  const qqEmail = useSessionStore((state) => state.qqEmail);
  const qqAuthCode = useSessionStore((state) => state.qqAuthCode);
  const deepseekKey = useSessionStore((state) => state.deepseekKey);
  const qqConfigured = Boolean(qqEmail && qqAuthCode);
  const queryClient = useQueryClient();
  const { data: health } = useQuery({ queryKey: ["health"], queryFn: getHealth });
  const deepseekReady = Boolean(deepseekKey) || Boolean(health?.deepseek_configured);

  useEffect(() => {
    if (!qqEmail || !qqAuthCode) return;
    const timer = window.setInterval(() => {
      syncEmailReplies()
        .then((result) => {
          if (result.data.inserted > 0 || result.data.updated > 0) {
            queryClient.invalidateQueries({ queryKey: ["applications"] });
            queryClient.invalidateQueries({ queryKey: ["email-replies"] });
            queryClient.invalidateQueries({ queryKey: ["reminders"] });
          }
        })
        .catch(() => undefined);
    }, 5 * 60 * 1000);
    return () => window.clearInterval(timer);
  }, [qqEmail, qqAuthCode, queryClient]);

  const selectedKey = useMemo(() => {
    if (location.pathname === "/") return "/";
    const match = menuItems.find((item) => item.key !== "/" && location.pathname.startsWith(item.key));
    return match?.key ?? "/";
  }, [location.pathname]);

  return (
    <Layout className="app-shell">
      <Sider
        className="app-sider"
        width={238}
        breakpoint="lg"
        collapsedWidth={0}
        theme="dark"
      >
        <div className="brand">
          <div className="brand-mark">职</div>
          <div>
            <div className="brand-name">职途</div>
            <div className="brand-sub">NLCRA 求职工作台</div>
          </div>
        </div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[selectedKey]}
          items={menuItems}
          onClick={({ key }) => navigate(key)}
          className="app-menu"
        />
        <div className="sider-note">
          <ApiOutlined />
          <span>DeepSeek / 猎聘 / 邮箱 / 本机助手</span>
        </div>
      </Sider>

      <Layout>
        <Header className="app-header">
          <div>
            <Typography.Text className="header-kicker">NLCRA / FEASIBILITY BUILD</Typography.Text>
            <Typography.Title level={4} className="header-title">
              {pageTitles[selectedKey] ?? "职途"}
            </Typography.Title>
          </div>
          <Space size={8} wrap className="header-tags">
            <Tag color={token ? "green" : "default"}>{token ? "猎聘已连接" : "猎聘未连接"}</Tag>
            <Tag color={deepseekReady ? "blue" : "default"}>
              {deepseekReady ? "DeepSeek 已配置" : "DeepSeek 演示模式"}
            </Tag>
            <Tag color={qqConfigured ? "green" : "default"}>{qqConfigured ? "QQ 已配置" : "QQ 未配置"}</Tag>
            {health?.demo_mode && <Tag color="gold">演示数据可用</Tag>}
            {health?.access_code_required && <Tag color="purple">已启用访问码</Tag>}
            <Link to="/connect" className="header-link">
              连接配置
            </Link>
          </Space>
        </Header>

        <Content className="app-content">
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/connect" element={<Connect />} />
            <Route path="/jobs" element={<Jobs />} />
            <Route path="/outreach" element={<Outreach />} />
            <Route path="/agent" element={<Agent />} />
            <Route path="/resume" element={<Resume />} />
            <Route path="/chat" element={<Chat />} />
            <Route path="/settings" element={<Settings />} />
          </Routes>
        </Content>

        <Footer className="app-footer">
          NLCRA · 对话式简历与精准投放 · 猎聘 + 邮箱 + 官网渠道 + 本机 RPA 助手
        </Footer>
      </Layout>
    </Layout>
  );
}
