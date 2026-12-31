import { createTheme } from "@mui/material/styles";

/** Ink does the work, violet (primary) only marks selection, crop marks and focus. */
const ink = "#23211f";
const sheet = "#fffdf8";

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
      default: "#f8f6f0",
      paper: sheet,
    },
    text: {
      primary: ink,
      secondary: "#514d46",
    },
    divider: "rgba(35, 33, 31, 0.1)",
  },
  typography: {
    fontFamily: "var(--font-geist-sans), system-ui, sans-serif",
    h1: { fontSize: "2.25rem", lineHeight: "2.625rem", fontWeight: 500, letterSpacing: "-0.03em" },
    h2: { fontSize: "1.75rem", lineHeight: "2.125rem", fontWeight: 500, letterSpacing: "-0.02em" },
    h3: { fontSize: "1.5rem", lineHeight: "2rem", fontWeight: 500, letterSpacing: "-0.015em" },
    h4: { fontSize: "1.25rem", lineHeight: "1.75rem", fontWeight: 500 },
    h5: { fontSize: "1.125rem", lineHeight: "1.5rem", fontWeight: 500 },
    h6: { fontSize: "1rem", lineHeight: "1.5rem", fontWeight: 500 },
    body1: { fontSize: "1rem", lineHeight: "1.5rem" },
    body2: { fontSize: "0.875rem", lineHeight: "1.25rem" },
    caption: { fontSize: "0.75rem", lineHeight: "1rem" },
    button: { fontWeight: 500, textTransform: "none" },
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
          minHeight: "2.25rem",
          gap: "0.5rem",
          padding: "0.375rem 0.75rem",
          fontSize: "0.875rem",
          lineHeight: "1.25rem",
          letterSpacing: "normal",
          "&.Mui-focusVisible": {
            outline: "2px solid var(--mui-palette-primary-main)",
            outlineOffset: 2,
          },
          variants: [
            {
              props: { variant: "contained", color: "primary" },
              style: {
                color: sheet,
                backgroundColor: ink,
                "&:hover": { backgroundColor: "var(--mui-palette-text-secondary)" },
              },
            },
          ],
        },
        sizeLarge: { minHeight: "2.75rem", padding: "0.5rem 1rem", fontSize: "1rem", lineHeight: "1.5rem" },
        text: { color: "inherit", "&:hover": { backgroundColor: "var(--surface-raised)" } },
        outlined: {
          color: "inherit",
          borderColor: "var(--line-strong)",
          variants: [
            {
              props: { color: "error" },
              style: { color: "var(--mui-palette-error-main)" },
            },
          ],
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
        // Keep in step with the MuiInputLabel offsets below, or labels drift onto the border.
        input: {
          padding: "0.5rem 0.875rem",
          ".MuiInputAdornment-positionStart + &": { paddingLeft: 0 },
        },
        notchedOutline: {
          borderColor: "var(--line-strong)",
          "& legend": { fontSize: "0.857em" },
        },
      },
    },
    MuiFormControl: { defaultProps: { size: "small" } },
    MuiTextField: { defaultProps: { size: "small" } },
    MuiInputLabel: {
      styleOverrides: {
        root: {
          fontSize: "0.875rem",
          lineHeight: "1.25rem",
          variants: [
            {
              props: { variant: "outlined", size: "small" },
              style: { transform: "translate(14px, 8px) scale(1)" },
            },
            {
              props: { variant: "outlined", shrink: true },
              style: { transform: "translate(14px, -9px) scale(0.857)" },
            },
          ],
        },
      },
    },
    MuiFormControlLabel: {
      styleOverrides: { label: { fontSize: "0.875rem", lineHeight: "1.25rem" } },
    },
    MuiSelect: {
      defaultProps: { size: "small", variant: "outlined" },
    },
    MuiLinearProgress: {
      styleOverrides: {
        root: {
          height: "0.25rem",
          borderRadius: 2,
          backgroundColor: "var(--surface-raised)",
          variants: [
            {
              props: { color: "primary" },
              style: { "& .MuiLinearProgress-bar": { backgroundColor: ink } },
            },
          ],
        },
        bar: { "@media (prefers-reduced-motion: reduce)": { transition: "none" } },
      },
    },
    MuiCircularProgress: {
      defaultProps: { color: "inherit" },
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
