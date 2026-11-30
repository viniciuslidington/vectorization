"use client";

import Button from "@mui/material/Button";
import {
  ArrowDownRightIcon, ArrowRightIcon, BoundingBoxIcon, CircleHalfIcon, CopySimpleIcon,
  FilePdfIcon, FlowerIcon, IntersectIcon, MountainsIcon, PlusIcon, StackIcon, SunIcon, WindIcon,
} from "@phosphor-icons/react/ssr";
import { useEffect, useRef, useState } from "react";
import { LoginDialog } from "../auth/login-dialog";
import "./landing.css";

const demoMarks = [
  { name: "Norte", Icon: MountainsIcon, tone: "violet" },
  { name: "Órbita", Icon: SunIcon, tone: "orange" },
  { name: "Flora", Icon: FlowerIcon, tone: "green" },
  { name: "Vento", Icon: WindIcon, tone: "blue" },
] as const;

const benefits = [
  { Icon: BoundingBoxIcon, title: "Um arquivo, várias marcas", text: "Detecte regiões e ajuste os limites de cada logo antes de processar." },
  { Icon: CircleHalfIcon, title: "Controle sobre o fundo", text: "Peça transparência em lote e personalize as regiões que precisam manter o fundo." },
  { Icon: CopySimpleIcon, title: "Exportação pronta para uso", text: "Baixe SVG, PNG ou um PDF vetorial em lote no tamanho de página escolhido." },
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

function Demo() {
  return <figure className="landing-demo" aria-label="Exemplo de quatro marcas detectadas em um PDF e exportadas separadamente">
    <div className="demo-top">
      <span className="demo-file caption-1"><FilePdfIcon size={18} /> marcas.pdf</span>
      <span className="demo-kind caption-4">Exemplo de entrada</span>
    </div>
    <div className="demo-document" aria-hidden="true">
      {demoMarks.map(({ name, Icon, tone }) => <div className="demo-region" key={name} data-tone={tone}>
        <span className="demo-region-label">{name}</span>
        <Icon size={32} weight="duotone" />
      </div>)}
    </div>
    <div className="demo-connection"><ArrowDownRightIcon size={20} aria-hidden="true" /><span className="caption-4">Logos isolados</span></div>
    <div className="demo-exports" aria-hidden="true">
      {demoMarks.map(({ name, Icon, tone }) => <div className="demo-export" key={name} data-tone={tone}>
        <Icon size={29} weight="duotone" />
        <span className="caption-5">{name}.svg</span>
      </div>)}
    </div>
  </figure>;
}

function Tagline() {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    const node = heading.current;
    if (!node || !("IntersectionObserver" in window) || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      node.dataset.revealed = "true";
      observer.disconnect();
    }, { threshold: 0.35 });
    node.dataset.revealed = "false";
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const lines = ["Cada marca no seu arquivo.", "A mesma identidade, em qualquer tamanho."];
  let offset = 0;
  return <div className="landing-tagline">
    <h2 ref={heading} className="landing-heading-3" aria-label={lines.join(" ")}>
      {lines.map((line) => <span key={line} className="tagline-line" aria-hidden="true">
        {line.split(" ").map((word) => <span className="tagline-word" key={word}
          style={{ transitionDelay: `${offset++ * 55}ms` }}>{word} </span>)}
      </span>)}
    </h2>
  </div>;
}

export function LandingPage() {
  const [loginOpen, setLoginOpen] = useState(false);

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

  return <div className="landing">
    <a className="skip-link" href="#principal">Ir para o conteúdo</a>
    <header className="landing-header">
      <nav className="landing-nav" aria-label="Navegação principal">
        <a className="landing-brand" href="/" aria-current="page"><span className="landing-mark"><StackIcon size={22} weight="bold" aria-hidden="true" /></span> Logo Vectorization</a>
        <div className="landing-nav-links"><a href="#como-funciona">Como funciona</a><a href="#perguntas">Perguntas</a></div>
        <Button type="button" variant="outlined" onClick={() => setLoginOpen(true)}>Entrar <ArrowRightIcon size={16} aria-hidden="true" /></Button>
      </nav>
    </header>

    <main id="principal" tabIndex={-1}>
      <section className="landing-hero landing-width" aria-labelledby="landing-title">
        <div className="landing-hero-copy">
          <h1 id="landing-title">Separe seus logos.<br />Exporte em vetor.</h1>
          <p className="body-3">Extraia várias marcas de um PDF ou imagem, ajuste o fundo de cada uma e prepare os arquivos para design e impressão.</p>
          <Button type="button" size="large" variant="contained" onClick={() => setLoginOpen(true)}>
            Acessar a mesa <ArrowRightIcon size={20} aria-hidden="true" />
          </Button>
          <p className="landing-formats caption-1"><IntersectIcon size={19} aria-hidden="true" /> SVG, PNG e PDF vetorial</p>
        </div>
        <Demo />
      </section>

      <section className="landing-benefits landing-width" aria-label="Recursos da mesa">
        {benefits.map(({ Icon, title, text }) => <article key={title} className="landing-benefit">
          <Icon size={25} aria-hidden="true" />
          <h2 className="title-3">{title}</h2>
          <p className="caption-2">{text}</p>
        </article>)}
      </section>

      <div className="landing-width"><Tagline /></div>

      <section className="landing-steps landing-width" id="como-funciona" aria-labelledby="steps-heading">
        <h2 className="landing-heading-3" id="steps-heading">Do arquivo à exportação</h2>
        <ol>
          {steps.map(([heading, text]) => <li key={heading}>
            <div><h3 className="title-3">{heading}</h3><p className="body-3">{text}</p></div>
          </li>)}
        </ol>
      </section>

      <section className="landing-faq landing-width" id="perguntas" aria-labelledby="faq-heading">
        <h2 className="landing-heading-3" id="faq-heading">Perguntas frequentes</h2>
        <div>{questions.map(([id, question, answer]) => <details key={id} id={id}>
          <summary className="title-3">{question}<PlusIcon size={19} aria-hidden="true" /></summary>
          <p className="body-3">{answer}</p>
        </details>)}</div>
      </section>

      <section className="landing-final landing-width" aria-labelledby="final-heading">
        <h2 id="final-heading" className="landing-heading-3">Seu próximo arquivo começa aqui.</h2>
        <Button type="button" size="large" variant="contained" onClick={() => setLoginOpen(true)}>
          Acessar a mesa <ArrowRightIcon size={20} aria-hidden="true" />
        </Button>
      </section>
    </main>

    <footer className="landing-footer landing-width">
      <a className="landing-brand" href="/"><StackIcon size={20} aria-hidden="true" /> Logo Vectorization</a>
      <div className="landing-footer-links"><a href="#acesso">Condições de acesso</a><a href="#privacidade">Privacidade</a></div>
    </footer>
    {loginOpen && <LoginDialog close={closeLogin} />}
  </div>;
}
