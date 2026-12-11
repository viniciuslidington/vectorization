"use client";

import Button from "@mui/material/Button";
import {
  ArrowRightIcon, ListIcon, PlusIcon, StackIcon,
} from "@phosphor-icons/react/ssr";
import { useEffect, useRef, useState } from "react";
import { LoginDialog } from "../auth/login-dialog";
import { useSectionScroll } from "./use-section-scroll";
import { VectorScene } from "./vector-scene";
import "./landing.css";

const benefits = [
  { title: "Um arquivo, vários logos", text: "Revise as regiões detectadas e ajuste o recorte de cada logo" },
  { title: "Fundo por região", text: "Aplique transparência em lote e mantenha o fundo onde precisar" },
  { title: "Arquivos para tela e impressão", text: "Baixe SVG, PNG ou um PDF vetorial em lote no tamanho de página escolhido" },
] as const;

const steps = [
  ["Envie o arquivo", "Comece com um PDF ou uma imagem que contenha os logos."],
  ["Revise as regiões", "Confira a detecção e ajuste o recorte e o fundo de cada marca."],
  ["Exporte os resultados", "Baixe os logos aprovados separadamente ou em um único PDF."],
] as const;

const questions = [
  ["formatos", "Quais arquivos posso enviar?", "Você pode enviar PDF, PNG, JPEG ou WebP."],
  ["multiplos", "Posso extrair vários logos de um PDF?", "Sim. A mesa mostra as regiões detectadas para você revisar e selecionar quais quer processar."],
  ["fundo", "A transparência funciona em todos os arquivos?", "Depende de como o fundo foi salvo. Se o app não conseguir separá-lo do logo com segurança, a região fica para revisão."],
  ["pdf", "Como funciona o PDF em lote?", "Cada logo aprovado vai para uma página. Você pode escolher A0 a A6, em retrato ou paisagem, ou informar as medidas."],
  ["acesso", "Como acesso a mesa de vetorização?", "Na versão hospedada, clique em Acessar a mesa e informe a chave fornecida por quem administra o acesso."],
  ["privacidade", "O que acontece com os arquivos enviados?", "A mesa guarda os arquivos e resultados temporariamente durante a sessão. Você pode descartar o arquivo no editor e baixar os resultados que deseja manter."],
] as const;

export function LandingPage() {
  const [loginOpen, setLoginOpen] = useState(false);
  const mobileMenu = useRef<HTMLDetailsElement>(null);
  const followSection = useSectionScroll();

  useEffect(() => {
    const url = new URL(window.location.href);
    if (url.searchParams.get("entrar") !== "1") return;
    setLoginOpen(true);
    url.searchParams.delete("entrar");
    window.history.replaceState(null, "", url);
  }, []);

  function closeLogin() {
    setLoginOpen(false);
  }

  function closeMobileMenu() {
    if (mobileMenu.current) mobileMenu.current.open = false;
  }

  return <div className="landing" onClick={followSection}>
    <a className="skip-link" href="#principal">Ir para o conteúdo</a>
    <header className="landing-header">
      <nav className="landing-nav landing-width" aria-label="Navegação principal">
        <a className="landing-brand" href="/" aria-current="page"><StackIcon size={18} aria-hidden="true" /> Logo Vectorization</a>
        <div className="landing-nav-actions">
          <div className="landing-nav-links"><a href="#como-funciona">Como funciona</a><a href="#perguntas">Perguntas</a></div>
          <Button className="landing-sign-in" type="button" onClick={() => setLoginOpen(true)}>Entrar</Button>
          <details className="landing-mobile-menu" ref={mobileMenu}>
            <summary aria-label="Menu"><ListIcon size={18} aria-hidden="true" /></summary>
            <div className="landing-mobile-links">
              <a href="#como-funciona" onClick={closeMobileMenu}>Como funciona</a>
              <a href="#perguntas" onClick={closeMobileMenu}>Perguntas</a>
            </div>
          </details>
        </div>
      </nav>
    </header>

    <main id="principal" tabIndex={-1}>
      <section className="landing-hero-region" aria-labelledby="landing-title">
        <div className="landing-hero landing-width">
          <div className="landing-hero-copy">
            <h1 id="landing-title">Extraia logos de PDFs e imagens</h1>
            <p className="landing-intro">Revise os recortes, ajuste o fundo de cada marca e exporte em SVG, PNG ou PDF vetorial</p>
            <Button type="button" size="large" variant="contained" onClick={() => setLoginOpen(true)}>
              Acessar a mesa <ArrowRightIcon size={18} aria-hidden="true" />
            </Button>
          </div>
          <VectorScene />
        </div>
      </section>

      <section className="landing-benefits landing-width" aria-label="Recursos da mesa">
        {benefits.map(({ title, text }) => <article key={title} className="landing-benefit">
          <h2 className="title-3">{title}</h2>
          <p className="caption-2">{text}</p>
        </article>)}
      </section>

      <div className="landing-tagline landing-width">
        <h2 className="landing-heading-3">A mesma marca em qualquer tamanho</h2>
      </div>

      <section className="landing-steps landing-width" id="como-funciona" tabIndex={-1} aria-labelledby="steps-heading">
        <h2 className="landing-heading-3" id="steps-heading">Do arquivo à exportação</h2>
        <ol>
          {steps.map(([heading, text]) => <li key={heading}>
            <div><h3 className="title-3">{heading}</h3><p className="body-3">{text}</p></div>
          </li>)}
        </ol>
      </section>

      <section className="landing-faq landing-width" id="perguntas" tabIndex={-1} aria-labelledby="faq-heading">
        <h2 className="landing-heading-3" id="faq-heading">Perguntas frequentes</h2>
        <div>{questions.map(([id, question, answer]) => <details key={id} id={id} tabIndex={-1}>
          <summary className="title-3">{question}<PlusIcon size={19} aria-hidden="true" /></summary>
          <p className="body-3">{answer}</p>
        </details>)}</div>
      </section>

      <section className="landing-final landing-width" aria-labelledby="final-heading">
        <h2 id="final-heading" className="landing-heading-3">Abra um arquivo na mesa</h2>
        <Button type="button" size="large" variant="contained" onClick={() => setLoginOpen(true)}>
          Acessar a mesa <ArrowRightIcon size={18} aria-hidden="true" />
        </Button>
      </section>
    </main>

    <footer className="landing-footer landing-width">
      <a className="landing-brand" href="/"><StackIcon size={18} aria-hidden="true" /> Logo Vectorization</a>
      <div className="landing-footer-links"><a href="#acesso">Condições de acesso</a><a href="#privacidade">Privacidade</a></div>
    </footer>
    {loginOpen && <LoginDialog close={closeLogin} />}
  </div>;
}
