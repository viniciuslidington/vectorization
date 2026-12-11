"use client";

import LinearProgress from "@mui/material/LinearProgress";
import { authCopy } from "../../content/auth.pt-BR";

export type PasswordStrengthLevel = "empty" | "tooShort" | "fair" | "good" | "strong";

export function evaluatePasswordStrength(password: string): {
  level: PasswordStrengthLevel;
  score: number;
  meetsMinimum: boolean;
} {
  if (!password) {
    return { level: "empty", score: 0, meetsMinimum: false };
  }
  if (password.length < 10) {
    const progress = Math.max(10, Math.min(35, Math.round((password.length / 10) * 35)));
    return { level: "tooShort", score: progress, meetsMinimum: false };
  }

  let variety = 0;
  if (/[a-z]/.test(password)) variety += 1;
  if (/[A-Z]/.test(password)) variety += 1;
  if (/\d/.test(password)) variety += 1;
  if (/[^A-Za-z0-9]/.test(password)) variety += 1;

  if (password.length >= 14 && variety >= 3) {
    return { level: "strong", score: 100, meetsMinimum: true };
  }
  if (password.length >= 12 || variety >= 3) {
    return { level: "good", score: 75, meetsMinimum: true };
  }
  return { level: "fair", score: 50, meetsMinimum: true };
}

export function PasswordStrength({ password }: { password: string }) {
  const { level, score } = evaluatePasswordStrength(password);
  const color =
    level === "strong" || level === "good"
      ? "success"
      : level === "fair"
        ? "warning"
        : "error";

  return (
    <div className="auth-strength">
      <div className="auth-strength-row">
        <span className="caption-4">{authCopy.passwordStrength.label}</span>
        <span className="caption-4">{authCopy.passwordStrength.minRule}</span>
      </div>
      <LinearProgress
        variant="determinate"
        value={score}
        color={level === "empty" ? "primary" : color}
        aria-label={authCopy.passwordStrength.label}
      />
      <p className="caption-5" role="status">
        {authCopy.passwordStrength.levels[level]}
      </p>
    </div>
  );
}
