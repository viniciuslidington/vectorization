"use client";

import Divider from "@mui/material/Divider";
import Drawer from "@mui/material/Drawer";
import IconButton from "@mui/material/IconButton";
import InputAdornment from "@mui/material/InputAdornment";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import {
  CaretDownIcon,
  FolderOpenIcon,
  HouseIcon,
  ListIcon,
  MagnifyingGlassIcon,
  SidebarSimpleIcon,
  SignOutIcon,
  SparkleIcon,
  StackIcon,
  UserCircleIcon,
  XIcon,
} from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { commonCopy } from "../content/common.pt-BR";
import { UsageMeter } from "./UsageMeter";
import "./ui.css";

const NAV_ITEMS = [
  { href: "/app", label: commonCopy.nav.home, Icon: HouseIcon, exact: true },
  { href: "/app/projetos", label: commonCopy.nav.projects, Icon: FolderOpenIcon, exact: false },
  { href: "/app/logos", label: commonCopy.nav.logos, Icon: SparkleIcon, exact: false },
] as const;

export type AppShellUser = {
  email: string;
  displayName?: string | null;
};

export type AppShellUsage = {
  label: string;
  used: number;
  limit: number;
  hint?: string;
};

function getInitials(user?: AppShellUser | null): string {
  const source = user?.displayName?.trim() || user?.email || "U";
  return source.slice(0, 2).toUpperCase();
}

export function AppShell({
  user,
  usage,
  banner,
  searchQuery = "",
  onSearchSubmit,
  onSignOut,
  signingOut = false,
  children,
}: {
  user?: AppShellUser | null;
  usage?: AppShellUsage;
  banner?: ReactNode;
  searchQuery?: string;
  onSearchSubmit?: (query: string) => void;
  onSignOut?: () => void;
  signingOut?: boolean;
  children: ReactNode;
}) {
  const pathname = usePathname() ?? "/app";
  const router = useRouter();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [query, setQuery] = useState(searchQuery);
  const [menuAnchor, setMenuAnchor] = useState<HTMLElement | null>(null);

  const isNavActive = (href: string, exact: boolean) => {
    if (exact) return pathname === href;
    if (href === "/app/projetos" && pathname.startsWith("/app/projeto")) return true;
    return pathname === href || pathname.startsWith(`${href}/`);
  };

  function handleSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = query.trim();
    if (onSearchSubmit) {
      onSearchSubmit(trimmed);
      return;
    }
    const target = trimmed
      ? `/app/projetos?q=${encodeURIComponent(trimmed)}`
      : "/app/projetos";
    router.push(target);
  }

  const sidebarNav = (isMobileDrawer: boolean) => (
    <>
      <div className="ui-sidebar-top">
        <Link
          href="/app"
          className="ui-brand"
          onClick={() => {
            if (isMobileDrawer) setMobileOpen(false);
          }}
        >
          <span className="ui-brand-mark" aria-hidden="true">
            <StackIcon size={18} weight="duotone" />
          </span>
          {(!collapsed || isMobileDrawer) ? (
            <span className="ui-brand-text">{commonCopy.brandName}</span>
          ) : null}
        </Link>
        {isMobileDrawer ? (
          <IconButton
            size="small"
            aria-label={commonCopy.nav.closeMenu}
            onClick={() => setMobileOpen(false)}
          >
            <XIcon size={18} aria-hidden="true" />
          </IconButton>
        ) : (
          <IconButton
            size="small"
            aria-label={collapsed ? commonCopy.nav.expandSidebar : commonCopy.nav.collapseSidebar}
            aria-expanded={!collapsed}
            onClick={() => setCollapsed((prev) => !prev)}
          >
            <SidebarSimpleIcon size={18} aria-hidden="true" />
          </IconButton>
        )}
      </div>

      <nav aria-label="Navegação do aplicativo">
        <ul className="ui-nav-list">
          {NAV_ITEMS.map(({ href, label, Icon, exact }) => {
            const active = isNavActive(href, exact);
            return (
              <li key={href}>
                <Link
                  href={href}
                  className="ui-nav-link"
                  aria-current={active ? "page" : undefined}
                  aria-label={collapsed && !isMobileDrawer ? label : undefined}
                  onClick={() => {
                    if (isMobileDrawer) setMobileOpen(false);
                  }}
                >
                  <Icon size={20} weight={active ? "fill" : "regular"} aria-hidden="true" />
                  {(!collapsed || isMobileDrawer) ? <span>{label}</span> : null}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>

      {usage && (!collapsed || isMobileDrawer) ? (
        <div className="ui-sidebar-footer">
          <UsageMeter
            label={usage.label}
            used={usage.used}
            limit={usage.limit}
            hint={usage.hint}
          />
        </div>
      ) : null}
    </>
  );

  return (
    <div className="ui-shell">
      <a className="ui-skip-link" href="#app-main">
        {commonCopy.skipToContent}
      </a>

      <aside className="ui-sidebar" data-collapsed={collapsed} aria-label="Barra lateral">
        {sidebarNav(false)}
      </aside>

      <Drawer
        anchor="left"
        open={mobileOpen}
        onClose={() => setMobileOpen(false)}
        slotProps={{ paper: { sx: { width: "16rem", display: "flex", flexDirection: "column" } } }}
      >
        {sidebarNav(true)}
      </Drawer>

      <div className="ui-shell-main">
        <header className="ui-topbar">
          <div className="ui-topbar-left">
            <span className="ui-mobile-menu-btn">
              <IconButton
                aria-label={commonCopy.nav.openMenu}
                aria-expanded={mobileOpen}
                onClick={() => setMobileOpen(true)}
              >
                <ListIcon size={20} aria-hidden="true" />
              </IconButton>
            </span>

            <form role="search" className="ui-search-form" onSubmit={handleSearch}>
              <TextField
                fullWidth
                size="small"
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={commonCopy.nav.searchPlaceholder}
                slotProps={{
                  htmlInput: { "aria-label": commonCopy.nav.searchLabel },
                  input: {
                    startAdornment: (
                      <InputAdornment position="start">
                        <MagnifyingGlassIcon size={16} aria-hidden="true" />
                      </InputAdornment>
                    ),
                  },
                }}
              />
            </form>
          </div>

          <div className="ui-topbar-right">
            <button
              type="button"
              className="ui-user-trigger"
              aria-haspopup="menu"
              aria-expanded={Boolean(menuAnchor)}
              onClick={(event) => setMenuAnchor(event.currentTarget)}
            >
              <span className="ui-user-avatar" aria-hidden="true">
                {getInitials(user)}
              </span>
              <span className="ui-user-label">
                {user?.displayName || user?.email || commonCopy.nav.account}
              </span>
              <span className="ui-sr-only"> — {commonCopy.nav.userMenuLabel}</span>
              <CaretDownIcon size={14} aria-hidden="true" />
            </button>

            <Menu
              anchorEl={menuAnchor}
              open={Boolean(menuAnchor)}
              onClose={() => setMenuAnchor(null)}
              anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
              transformOrigin={{ vertical: "top", horizontal: "right" }}
            >
              {user?.email ? (
                <MenuItem disabled sx={{ opacity: "1 !important" }}>
                  <span className="caption-4">{user.email}</span>
                </MenuItem>
              ) : null}
              {user?.email ? <Divider /> : null}
              <MenuItem
                component={Link}
                href="/app/conta"
                onClick={() => setMenuAnchor(null)}
                sx={{ gap: 2 }}
              >
                <UserCircleIcon size={18} aria-hidden="true" />
                {commonCopy.nav.account}
              </MenuItem>
              {onSignOut ? (
                <MenuItem
                  disabled={signingOut}
                  onClick={() => {
                    setMenuAnchor(null);
                    onSignOut();
                  }}
                  sx={{ gap: 2 }}
                >
                  <SignOutIcon size={18} aria-hidden="true" />
                  {signingOut ? commonCopy.nav.signingOut : commonCopy.nav.signOut}
                </MenuItem>
              ) : null}
            </Menu>
          </div>
        </header>

        {banner ? <div style={{ padding: "0.75rem 1.5rem 0" }}>{banner}</div> : null}

        <main id="app-main" className="ui-content" tabIndex={-1}>
          {children}
        </main>
      </div>
    </div>
  );
}
