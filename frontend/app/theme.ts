import { createTheme } from "@mui/material/styles";

export const theme = createTheme({
  cssVariables: true,
  palette: {
    primary: { main: "#5638b4", dark: "#452b94", light: "#f1edfb" },
    background: { default: "#f5f4f1", paper: "#fff" },
    text: { primary: "#202127", secondary: "#595960" },
    divider: "#e4e1da",
    error: { main: "#7d271d" },
  },
  typography: {
    fontFamily: "var(--font-geist-sans), system-ui, sans-serif",
    button: { fontWeight: 600, textTransform: "none" },
  },
  shape: { borderRadius: 8 },
  components: {
    MuiButton: {
      defaultProps: { disableElevation: true, disableRipple: true },
      styleOverrides: {
        root: {
          minWidth: 0,
          gap: "0.5rem",
          padding: "0.5rem 0.75rem",
          fontSize: "0.875rem",
          lineHeight: "1.25rem",
          letterSpacing: "normal",
          "&.Mui-focusVisible": {
            outline: "2px solid var(--mui-palette-primary-main)",
            outlineOffset: 2,
          },
        },
        sizeLarge: { fontSize: "1rem", lineHeight: "1.5rem" },
        text: { color: "inherit" },
        outlined: {
          color: "inherit",
          borderColor: "#d5d1cb",
          '&[aria-pressed="true"]': {
            color: "var(--mui-palette-primary-dark)",
            backgroundColor: "var(--mui-palette-primary-light)",
            borderColor: "var(--mui-palette-primary-main)",
          },
        },
      },
    },
    MuiPaper: { defaultProps: { variant: "outlined" } },
    MuiOutlinedInput: {
      defaultProps: { size: "small" },
      styleOverrides: {
        root: { minWidth: 0, fontSize: "0.875rem", lineHeight: "1.25rem", backgroundColor: "var(--mui-palette-background-paper)" },
        input: { padding: "0.5rem" },
        notchedOutline: { borderColor: "#d5d1cb" },
      },
    },
    MuiSelect: {
      defaultProps: { size: "small", variant: "outlined" },
    },
    MuiLinearProgress: {
      styleOverrides: {
        root: { height: "0.5rem", borderRadius: 4 },
        bar: { "@media (prefers-reduced-motion: reduce)": { transition: "none" } },
      },
    },
  },
});
