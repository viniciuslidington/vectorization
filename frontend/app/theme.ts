import { createTheme } from "@mui/material/styles";

export const theme = createTheme({
  cssVariables: true,
  spacing: 4,
  palette: {
    primary: {
      main: "#5638b4",
      dark: "#452b94",
      light: "#f1edfb",
      contrastText: "#ffffff",
    },
    secondary: {
      main: "#3e3a4a",
      dark: "#25222d",
      light: "#efedf4",
      contrastText: "#ffffff",
    },
    success: {
      main: "#1e6f4c",
      dark: "#145338",
      light: "#e6f5ee",
      contrastText: "#ffffff",
    },
    warning: {
      main: "#945200",
      dark: "#713d00",
      light: "#fef3dc",
      contrastText: "#ffffff",
    },
    error: {
      main: "#7d271d",
      dark: "#5e1c14",
      light: "#fbeae8",
      contrastText: "#ffffff",
    },
    info: {
      main: "#1e5b8a",
      dark: "#154266",
      light: "#e7f1fa",
      contrastText: "#ffffff",
    },
    background: {
      default: "#f5f4f1",
      paper: "#ffffff",
    },
    text: {
      primary: "#202127",
      secondary: "#595960",
    },
    divider: "#e4e1da",
  },
  typography: {
    fontFamily: "var(--font-geist-sans), system-ui, sans-serif",
    h1: { fontSize: "2.25rem", lineHeight: "2.625rem", fontWeight: 600, letterSpacing: "-0.03em" },
    h2: { fontSize: "1.75rem", lineHeight: "2.125rem", fontWeight: 600, letterSpacing: "-0.02em" },
    h3: { fontSize: "1.5rem", lineHeight: "2rem", fontWeight: 600, letterSpacing: "-0.015em" },
    h4: { fontSize: "1.25rem", lineHeight: "1.75rem", fontWeight: 600 },
    h5: { fontSize: "1.125rem", lineHeight: "1.5rem", fontWeight: 600 },
    h6: { fontSize: "1rem", lineHeight: "1.5rem", fontWeight: 600 },
    body1: { fontSize: "1rem", lineHeight: "1.5rem" },
    body2: { fontSize: "0.875rem", lineHeight: "1.25rem" },
    caption: { fontSize: "0.75rem", lineHeight: "1rem" },
    button: { fontWeight: 600, textTransform: "none" },
  },
  shape: { borderRadius: 8 },
  zIndex: {
    mobileStepper: 1000,
    fab: 1050,
    speedDial: 1050,
    appBar: 1100,
    drawer: 1200,
    modal: 1300,
    snackbar: 1400,
    tooltip: 1500,
  },
  components: {
    MuiButtonBase: {
      styleOverrides: {
        root: {
          "@media (prefers-reduced-motion: reduce)": {
            transition: "none !important",
          },
        },
      },
    },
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
        root: {
          minWidth: 0,
          fontSize: "0.875rem",
          lineHeight: "1.25rem",
          backgroundColor: "var(--mui-palette-background-paper)",
        },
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
    MuiCircularProgress: {
      styleOverrides: {
        root: {
          "@media (prefers-reduced-motion: reduce)": {
            animationDuration: "3s",
          },
        },
      },
    },
  },
});
