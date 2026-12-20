import SectionNotch from "./SectionNotch";
import { Icon } from "../../../../components/Brand";

function Attachment({ title, children }) {
  return (
    <details className="handoff-attachment" name="handoff-attachments">
      <summary>{title}<Icon name="plus" /></summary>
      <div>{children}</div>
    </details>
  );
}

export default function Handoff() {
  return (
    <section
      className={`
          landing-folder handoff-section [--text:#11121a] [--muted:#62616d] [--line:#11121a22] [--accent:#6740b8] text-(--text)
          bg-(--paper) scheme-light py-18 max-[767.01px]:py-[50px]
        `}
      id="example"
      data-nav-theme="light"
      aria-labelledby="example-title"
    >
      <SectionNotch variant="handoff" />
      <div data-reveal="gentle" className={`
          wrap w-[min(1480px,calc(100%-112px))] max-[1100.01px]:w-[calc(100%-64px)]
          max-[767.01px]:w-[calc(100%-40px)] handoff-layout grid-cols-[1fr_1fr] gap-[75px] max-[1100.01px]:gap-10
          max-[767.01px]:grid-cols-[1fr] max-[767.01px]:gap-7 grid items-center mx-auto
        `}>
        <div className={`
          handoff-copy [&_h2]:mt-[22px] [&_>_p:not(.label)]:max-w-130 [&_>_p:not(.label)]:text-[19px]
          [&_>_p:not(.label)]:text-(--muted) [&_>_p:not(.label)]:mt-5 [&_.text-link]:mt-4
        `}>
          <p className={`
          label inline-flex items-center gap-[10px] font-(family-name:--mono) [font-variant-ligatures:none] [font:400_15px/1.6_var(--mono)] uppercase
          tracking-[0.07em] text-(--muted)
        `}><span className="text-(--accent) font-medium">{"01"}</span><span>{"The handoff"}</span></p>
          <h2 id="example-title">
            {"The change is small."}
            <br />
            {"The context isn’t."}
          </h2>
          <p>
            {
              "A focused diff, the source behind it, and the results of sandbox checks. Open each attachment to see what comes with the draft."
            }
          </p>
          <a className={`
          text-link inline-flex items-center gap-[10px] py-[10px] text-[17px] underline-offset-[5px]
          [&:hover]:underline
        `} href="#repair">
            {"Follow this repair "}
            <Icon name="arrow-down" className="icon w-[18px] h-[18px] fill-current flex-[0_0_18px] align-middle pointer-events-none" />
          </a>
        </div>
        <article className={`
          handoff-draft [--text:#eeedf3] [--muted:#aaa8b6] [--line:#ffffff20] [--accent:#bda4ff] bg-(--surface)
          text-(--text) min-w-0 [border:1px_solid_#ffffff26] rounded-[12px] overflow-hidden
        `}>
          <div className={`
          draft-toolbar flex items-center justify-between gap-3 [border-bottom:1px_solid_var(--line)] p-[14px_20px]
          max-[767.01px]:p-[12px_14px]
        `}>
            <span className={`
          label font-(family-name:--mono) [font-variant-ligatures:none] [font:400_13px/1.7_var(--mono)] uppercase
          tracking-[0.07em] text-(--muted)
        `}>{"Illustrative / RPH-0482"}</span>
            <span className="draft-status text-(--accent) text-[15px]">{"Awaiting review"}</span>
          </div>
          <div className={`
          draft-heading flex items-center gap-4 p-[28px_24px] [&_>_.icon]:w-12 [&_>_.icon]:h-12
          [&_>_.icon]:basis-[48px] [&_>_.icon]:p-[10px] [&_>_.icon]:[border:1px_solid_#ffffff28] [&_>_.icon]:rounded-[8px] [&_h3]:text-[24px]
          [&_.mono]:text-[15px] [&_.mono]:text-(--muted) [&_.mono]:mt-[5px] [&_.mono]:wrap-anywhere
          max-[767.01px]:p-[20px_14px] max-[767.01px]:gap-3 max-[767.01px]:[&_h3]:text-[19px]
        `}>
            <Icon name="git-pull-request" className="icon w-[18px] h-[18px] fill-current flex-[0_0_18px] align-middle pointer-events-none" />
            <div>
              <h3>{"Align the readiness probe"}</h3>
              <p className="mono font-(family-name:--mono) [font-variant-ligatures:none] text-[16px]">{"payments-api / deploy/deployment.yaml"}</p>
            </div>
          </div>
          <div className={`
          draft-diff m-[0_20px_22px] bg-[#101017] p-[16px_20px] rounded-[8px] [&_code]:block [&_code]:text-[17px]
          [&_code]:leading-[1.9] max-[767.01px]:mx-[14px]
        `}>
            <code className="deletion text-[#e8aba8]">{"− port: 8081"}</code>
            <code className="addition text-[#b8c9a9]">{"+ port: 8080"}</code>
          </div>
          <div className="handoff-attachments">
            <Attachment title="Inspect the full diff">
              <p>Only the probe port changes in this illustrative deployment.</p>
              <pre><code><span className="text-[#cbb8f5]">{"readinessProbe:"}</span>{"\n  "}<span className="text-[#cbb8f5]">{"httpGet:"}</span>{"\n    "}<span className="text-[#cbb8f5]">{"path:"}</span>{" "}<span className="text-[#8cb4ff]">{"/healthz"}</span>{"\n"}<span className="text-[#e8aba8]">{"-   port: 8081\n"}</span><span className="text-[#b8c9a9]">{"+   port: 8080"}</span></code></pre>
            </Attachment>
            <Attachment title="Inspect the source evidence">
              <p>The Kubernetes event reports a refused connection on port 8081. The same revision's manifest declares container port 8080.</p>
              <pre><code><span className="text-[#e5c07b]">{"Warning"}</span>{"  "}<span className="text-[#e8aba8]">{"Unhealthy"}</span>{"  "}<span className="text-[#8cb4ff]">{"payments-api"}</span>{"\n"}<span className="text-[#8cb4ff]">{"GET :8081/healthz"}</span>{" → "}<span className="text-[#e8aba8]">{"connection refused"}</span>{"\n"}<span className="text-[#cbb8f5]">{"containerPort:"}</span>{" "}<span className="text-[#b8c9a9]">{"8080"}</span>{"\n"}<span className="text-[#cbb8f5]">{"revision:"}</span>{" "}<span className="text-[#b8c9a9]">{"a81f2c"}</span></code></pre>
              <p>This mismatch is the hypothesis tested in the sandbox.</p>
            </Attachment>
            <Attachment title="Inspect the validation summary">
              <ul>
                <li>Before: original failure reproduced.</li>
                <li>After: original failure signature absent.</li>
                <li>Required sandbox checks: passed.</li>
              </ul>
              <p>Scope: this illustrative isolated sandbox run. These checks do not establish production readiness.</p>
            </Attachment>
          </div>
          <div className={`
          draft-bottom flex justify-between flex-wrap gap-3 p-[15px_22px] [border-top:1px_solid_var(--line)]
          text-[15px] text-(--muted) [&_span:first-child]:flex [&_span:first-child]:items-center
          [&_span:first-child]:gap-[6px] [&_.icon]:w-[16px] [&_.icon]:h-[16px] [&_.icon]:basis-[16px]
          max-[767.01px]:p-[12px_14px]
        `}>
            <span>
              <Icon name="shield-check" className="icon w-[18px] h-[18px] fill-current flex-[0_0_18px] align-middle pointer-events-none" />
              {"Sandbox checks attached"}
            </span>
            <span>{"One field changed"}</span>
          </div>
        </article>
      </div>
    </section>
  );
}
