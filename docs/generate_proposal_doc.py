import docx
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


def set_cell_background(cell, fill_hex):
  tcPr = cell._element.get_or_add_tcPr()
  shd = OxmlElement('w:shd')
  shd.set(qn('w:val'), 'clear')
  shd.set(qn('w:color'), 'auto')
  shd.set(qn('w:fill'), fill_hex)
  tcPr.append(shd)


def add_code_block(doc, text):
  p = doc.add_paragraph()
  p.paragraph_format.space_before = Pt(6)
  p.paragraph_format.space_after = Pt(6)
  p.paragraph_format.left_indent = Inches(0.2)
  p.paragraph_format.right_indent = Inches(0.2)

  pPr = p._element.get_or_add_pPr()
  pBdr = OxmlElement('w:pBdr')
  for border_name in ['top', 'left', 'bottom', 'right']:
    border = OxmlElement(f'w:{border_name}')
    border.set(qn('w:val'), 'single')
    border.set(qn('w:sz'), '4')
    border.set(qn('w:space'), '4')
    border.set(qn('w:color'), 'CCCCCC')
    pBdr.append(border)
  pPr.append(pBdr)

  shd = OxmlElement('w:shd')
  shd.set(qn('w:val'), 'clear')
  shd.set(qn('w:color'), 'auto')
  shd.set(qn('w:fill'), 'F4F4F4')
  pPr.append(shd)

  run = p.add_run(text)
  run.font.name = 'Consolas'
  run.font.size = Pt(8.5)
  run.font.color.rgb = RGBColor(0x22, 0x22, 0x22)
  return p


def create_revised_proposal():
  doc = docx.Document()

  # Page Margins
  for section in doc.sections:
    section.top_margin = Inches(1.0)
    section.bottom_margin = Inches(1.0)
    section.left_margin = Inches(1.0)
    section.right_margin = Inches(1.0)

  # Normal Text Style
  styles = doc.styles
  normal_style = styles['Normal']
  normal_style.font.name = 'Calibri'
  normal_style.font.size = Pt(11)
  normal_style.font.color.rgb = RGBColor(0x22, 0x22, 0x22)

  # Title Header
  p_title = doc.add_paragraph()
  p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
  p_title.paragraph_format.space_after = Pt(2)

  run_course = p_title.add_run('CSE 573: SEMANTIC WEB MINING — PROJECT PROPOSAL\n')
  run_course.font.size = Pt(15)
  run_course.font.bold = True
  run_course.font.color.rgb = RGBColor(0x80, 0x00, 0x20)

  run_main_title = p_title.add_run(
      'Agentic Text-to-SQL via Extended Tuple Relational Calculus (E-TRC) and'
      ' Execution-Driven Self-Correction'
  )
  run_main_title.font.size = Pt(13)
  run_main_title.font.bold = True

  # Authors Block
  p_authors = doc.add_paragraph()
  p_authors.alignment = WD_ALIGN_PARAGRAPH.CENTER
  p_authors.paragraph_format.space_before = Pt(6)
  p_authors.paragraph_format.space_after = Pt(12)

  authors_text = (
      'Punarva Bettadamane Channabasappa (pbettada@asu.edu)\nAdvait Kankati'
      ' (akankati@asu.edu)\nVenkatesh Medasani (vmedasan@asu.edu)\nHarshinee'
      ' Nadiminty (hnadimin@asu.edu)\nOluwafemi Omotowa'
      ' (obomotow@asu.edu)\n\nSchool of Computing and Augmented Intelligence'
      ' (SCAI)\nArizona State University, Tempe, AZ, USA'
  )
  run_auth = p_authors.add_run(authors_text)
  run_auth.font.size = Pt(10)
  run_auth.italic = True

  # Helper for Headings
  def add_heading(text, level):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    run = p.add_run(text)
    run.bold = True
    if level == 1:
      run.font.size = Pt(13)
      run.font.color.rgb = RGBColor(0x80, 0x00, 0x20)
    else:
      run.font.size = Pt(11)
      run.font.color.rgb = RGBColor(0x33, 0x33, 0x33)
    return p

  # ABSTRACT
  add_heading('ABSTRACT', 1)
  doc.add_paragraph(
      'Translating natural language questions into executable Structured Query'
      ' Language (SQL) statements—commonly known as Text-to-SQL—remains a'
      ' fundamental challenge in semantic parsing and database management [1,'
      ' 2]. While single-shot generation using Large Language Models (LLMs)'
      ' shows promise, it frequently suffers from database schema'
      ' hallucinations, invalid join pathing, context window bloat, and'
      ' unverified query execution [3, 4]. To address these limitations, this'
      ' project proposes an Agentic Text-to-SQL Framework structured around'
      ' the LLM-Modulo paradigm [5]. The system decouples translation into five'
      ' specialized modules: question-aware schema linking, intermediate'
      ' logical planning using an Extended Tuple Relational Calculus (E-TRC)'
      ' representation, constrained SQL synthesis via defog/sqlcoder-7b-2,'
      ' execution-driven verification incorporating runtime feedback, and an'
      ' iterative orchestrator managing automated self-repair. We hypothesize'
      ' that decoupling logical intent from SQL syntax using E-TRC combined'
      ' with runtime execution feedback will significantly improve Execution'
      ' Accuracy (EX) and Exact Set Match (EM) over direct-generation'
      ' baselines on the Spider 1.0 Development benchmark and enterprise-scale'
      ' BIRD database subsets [1, 2].'
  )

  p_kw = doc.add_paragraph()
  r_kw_lbl = p_kw.add_run('Keywords: ')
  r_kw_lbl.bold = True
  p_kw.add_run(
      'Text-to-SQL, Agentic AI, LLM-Modulo, Extended Tuple Relational Calculus'
      ' (E-TRC), Schema Linking, Self-Correction, Spider Benchmark, BIRD'
      ' Dataset.'
  ).italic = True

  # 1. PROBLEM DEFINITION
  add_heading('1. PROBLEM DEFINITION', 1)
  doc.add_paragraph(
      'Relational databases store critical enterprise data, yet retrieving this'
      ' information typically requires proficiency in SQL [1, 2]. Text-to-SQL'
      ' systems seek to democratize data access by converting natural language'
      ' queries into valid executable statements [2]. However, direct'
      ' single-pass generation by LLMs introduces three core vulnerabilities:'
  )
  doc.add_paragraph(
      '1. Context Window Overload & Schema Noise: Passing raw database schemas'
      ' into LLM context windows degrades reasoning over complex multi-table'
      ' joins, particularly in enterprise settings with large schemas [2].\n2.'
      ' Semantic Drift & Syntax Hallucinations: Mapping natural language'
      ' directly to dialect-specific SQL syntax forces the model to perform'
      ' logical intent parsing and syntax generation simultaneously, leading'
      ' to invalid column references or bad join predicates [4, 6].\n3. Open-Loop'
      ' Failure Modes: Standard pipelines lack execution feedback, leaving'
      ' syntactically invalid or logically empty queries uncorrected [3, 5].'
  )

  doc.add_paragraph('System Pipeline Architecture:')
  add_code_block(
      doc,
      """┌─────────────────┐      ┌─────────────────┐      ┌─────────────────┐      ┌─────────────────┐
│ Natural Language│ ───► │ Question-Aware  │ ───► │ E-TRC Generator │ ───► │ SQL Synthesizer │
│     Query       │      │  Schema Linker  │      │ (Logic Planner) │      │(defog/sqlcoder) │
└─────────────────┘      └─────────────────┘      └─────────────────┘      └────────┬────────┘
                                                                                    │
                                                                                    ▼
┌─────────────────┐      ┌─────────────────┐      ┌─────────────────┐      ┌─────────────────┐
│ Validated Output│ ◄─── │ Executed Result │ ◄─── │ Runtime Feedback│ ◄─── │  Orchestrator   │
│  (Data Table)   │      │   (Database)    │      │    Verifier     │      │  (Self-Repair)  │
└─────────────────┘      └─────────────────┘      └─────────────────┘      └─────────────────┘""",
  )

  doc.add_paragraph(
      'To mitigate these failure modes, we present an agentic framework'
      ' that isolates reasoning stages through an intermediate declarative'
      ' logic representation—Extended Tuple Relational Calculus (E-TRC)—and'
      ' enforces dynamic self-repair via execution feedback [5, 7].'
  )

  # 2. DATASETS
  add_heading('2. DATASETS', 1)
  doc.add_paragraph(
      '• Spider 1.0 Benchmark (Dev Set): Primary evaluation dataset comprising'
      ' 10,181 question-SQL pairs across 200 databases spanning 138 domains'
      ' [1]. Evaluation focuses on the official Spider Development split'
      ' (1,034 validation examples) under the unseen database setting to test'
      ' structural cross-domain generalization [1].\n• BIRD Benchmark (Stretch'
      ' Evaluation Subset): To evaluate schema pruning under enterprise-scale'
      ' schema overload, we include a 20-database subset from the BIRD'
      ' benchmark (33.4 GB total raw databases), featuring large table sizes,'
      ' dirty data values, and complex foreign key graphs [2].\n• Local'
      ' Relational Test Harness (shop.sqlite): Lightweight, multi-table'
      ' SQLite database created for isolated component testing and automated'
      ' CI/CD verification of agent modules.'
  )

  # 3. STATE-OF-THE-ART
  add_heading('3. STATE-OF-THE-ART METHODS & ALGORITHMS', 1)
  doc.add_paragraph(
      '3.1 Early Neural Models: Seq2SQL [8] and SQLNet [9] framed query'
      ' parsing as sequence-to-sequence generation, but struggled with'
      ' multi-table joins due to unconstrained decoding spaces.\n\n3.2'
      ' Schema-Aware Graph Parsers: IRNet [6] introduced SemQL as an'
      ' intermediate representation to decouple schema linking from SQL'
      ' generation. RAT-SQL [4] and LGESQL [10] incorporated relation-aware'
      ' graph attention over database schemas. While effective at structural'
      ' encoding, these static architectures lack dynamic execution feedback'
      ' during inference.\n\n3.3 LLM-Based and Agentic Frameworks: PICARD [11]'
      ' introduced incremental constrained decoding for auto-regressive'
      ' parsers. Modern agentic frameworks like RESDSQL [12], DAIL-SQL [13],'
      ' and MAC-SQL [7] employ multi-agent orchestration for schema pruning'
      ' and iterative query refinement. However, existing agentic systems'
      ' generate SQL directly from text without formal logical abstractions.\n\n3.4'
      ' Novelty & Positioning: Our key contribution lies in introducing an'
      ' Extended Tuple Relational Calculus (E-TRC) logical layer within an'
      ' LLM-Modulo execution-feedback framework [5]. Unlike direct-to-SQL'
      ' self-correction (e.g., MAC-SQL [7]), E-TRC forces the agent to resolve'
      ' entity bindings, relational predicates, and aggregate scopes in first-order'
      ' logic before committing to SQL syntax.'
  )

  # 4. RESEARCH PLAN & PROPOSED METHODOLOGY
  add_heading('4. RESEARCH PLAN & PROPOSED METHODOLOGY', 1)

  add_heading('4.1 System Modules', 2)
  doc.add_paragraph(
      '1. Question-Aware Schema Linker: Combines SQLite PRAGMA metadata'
      ' introspection with BM25 keyword matching, cosine embedding'
      ' similarity, and LLM candidate selection to extract a minimal'
      ' question-relevant schema tree, eliminating unreferenced tables.\n2.'
      ' E-TRC Logic Generator: Driven by meta-llama/Llama-3.1-8B-Instruct via'
      ' few-shot prompting. To overcome pure TRC\'s inability to express SQL'
      ' operations, we define Extended TRC (E-TRC), augmenting first-order logic'
      ' with explicit operators for aggregation (COUNT, SUM, AVG, MIN, MAX),'
      ' grouping variables (GROUPBY), relational filters, and result ordering'
      ' (ORDERBY, LIMIT):\n'
      '     E-TRC Format: { t.name, SUM(o.amount) | Customer(t) ^ Order(o) ^'
      ' o.cust_id = t.id ^ GROUPBY(t.name) }\n3. SQL Synthesizer: Translates'
      ' the verified E-TRC logic representation into executable SQL code'
      ' using defog/sqlcoder-7b-2 on NVIDIA A100 GPUs, stripping markdown'
      ' artifacts.\n4. Runtime Feedback Verifier: Combines regex security'
      ' guardrails (blocking DROP/DELETE/UPDATE) with dual execution checks:\n  '
      ' - Static Check: Executes SQLite EXPLAIN queries on a read-only'
      ' URI to catch syntax errors.\n   - Dynamic Execution Check: Executes the'
      ' query against a dry-run instance, flagging runtime execution'
      ' anomalies such as unexpected empty sets (empty returns when data is'
      ' present), unhandled NULLs, or Cartesian product row-count explosions.\n5.'
      ' Orchestrator Loop: Captures verifier error logs and execution signals,'
      ' appending them as feedback to re-prompt the SQL Synthesizer for up to k'
      ' = 3 self-repair attempts.'
  )

  # 5. EVALUATION PLAN & ABLATION STUDIES
  add_heading('5. EVALUATION PLAN & ABLATION STUDIES', 1)

  add_heading('5.1 Evaluation Metrics', 2)
  doc.add_paragraph(
      '• Execution Accuracy (EX): Percentage of predicted queries yielding'
      ' identical execution tables as ground-truth queries on the Spider'
      ' Development split [1]:\n  EX = (1 / N) * SUM [ Exec(Q_pred) =='
      ' Exec(Q_gold) ]\n\n• Exact Set Match (EM): Evaluates component-level'
      ' set matching across SELECT, WHERE, GROUP BY, HAVING, ORDER BY, and JOIN'
      ' clauses, ignoring superficial alias or clause-ordering differences'
      ' [1].\n• Syntax Validity Rate: Proportion of generated queries'
      ' executing without throwing SQL engine errors.\n• Self-Repair'
      ' Recovery Rate: Percentage of failed initial queries successfully'
      ' corrected across retry steps (k = 1, 2, 3).'
  )

  add_heading('5.2 Baselines & Controlled Ablation Studies', 2)
  doc.add_paragraph(
      'To isolate the performance contributions of E-TRC and runtime'
      ' self-correction, we evaluate against both external baselines and internal'
      ' ablations:\n'
      '• External Baselines: Single-shot LLM (defog/sqlcoder-7b-2), RAT-SQL [4],'
      ' and LGESQL [10].\n'
      '• Ablation A (No-TRC Pipeline): NL Question + Schema -> SQL Synthesizer ->'
      ' Verifier. Isolates whether E-TRC logical abstraction provides'
      ' accuracy gains over direct SQL synthesis.\n'
      '• Ablation B (No-Verifier Open-Loop): NL Question + Schema -> E-TRC ->'
      ' SQL Synthesizer (No Verifier/Repair). Quantifies the specific impact of'
      ' the execution feedback repair loop.'
  )

  # 6. PROJECT TIMELINE
  add_heading('6. PROJECT TIMELINE', 1)
  table_timeline = doc.add_table(rows=1, cols=3)
  table_timeline.alignment = WD_TABLE_ALIGNMENT.CENTER
  hdr = table_timeline.rows[0].cells
  hdr[0].text = 'Milestone / Task'
  hdr[1].text = 'Description'
  hdr[2].text = 'Target Deadline'
  for cell in hdr:
    set_cell_background(cell, '800020')
    for p in cell.paragraphs:
      for r in p.runs:
        r.font.bold = True
        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

  timeline_data = [
      (
          'Environment & Data Pipeline Setup',
          (
              'Parallel setup of GPU conda environment, Spider Dev dataset'
              ' downloading, and local SQLite harness configuration.'
          ),
          'Oct 12, 2026',
      ),
      (
          'Proposal Formalization & Review',
          (
              'Finalize methodology, E-TRC formal grammar definition,'
              ' ablation strategy, and proposal submission.'
          ),
          'Oct 15, 2026',
      ),
      (
          'Core Agent Module Construction',
          (
              'Implement Question-Aware Schema Linker, E-TRC Generator,'
              ' SQL Synthesizer, and Verifier.'
          ),
          'Oct 28, 2026',
      ),
      (
          'Orchestrator & Self-Repair Loop',
          (
              'Integrate execution feedback loop; enable automated re-prompting'
              ' on static and runtime errors.'
          ),
          'Nov 8, 2026',
      ),
      (
          'Ablation & Benchmark Experiments',
          (
              'Execute full evaluation matrix on Spider Dev set and BIRD'
              ' subset across Baselines, Ablation A, and Ablation B.'
          ),
          'Nov 20, 2026',
      ),
      (
          'Project Presentation & Final Report',
          (
              'Consolidate evaluation metrics, error recovery analysis,'
              ' presentation slides, and final project paper.'
          ),
          'Dec 3, 2026',
      ),
  ]

  for item in timeline_data:
    row = table_timeline.add_row().cells
    row[0].text = item[0]
    row[1].text = item[1]
    row[2].text = item[2]

  # 7. DIVISION OF WORK
  add_heading('7. DIVISION OF WORK', 1)
  table_work = doc.add_table(rows=1, cols=2)
  table_work.alignment = WD_TABLE_ALIGNMENT.CENTER
  w_hdr = table_work.rows[0].cells
  w_hdr[0].text = 'Team Member'
  w_hdr[1].text = 'Primary Responsibilities'
  for cell in w_hdr:
    set_cell_background(cell, '800020')
    for p in cell.paragraphs:
      for r in p.runs:
        r.font.bold = True
        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

  work_data = [
      (
          'Oluwafemi Omotowa',
          (
              'GPU environment setup, Orchestrator control loop,'
              ' execution-driven verifier feedback integration, and harness'
              ' execution.'
          ),
      ),
      (
          'Punarva Bettadamane Channabasappa',
          (
              'Question-Aware Schema Linker (PRAGMA introspection + BM25/'
              ' embedding similarity matching) and table pruning logic.'
          ),
      ),
      (
          'Advait Kankati',
          (
              'E-TRC formal syntax definition, E-TRC Generator'
              ' (Llama-3.1-8B-Instruct few-shot prompt engineering), and logic'
              ' parsing.'
          ),
      ),
      (
          'Venkatesh Medasani',
          (
              'Dataset pipeline management (Spider 1.0 Dev split & BIRD 20-DB'
              ' subset), evaluation runner scripts, and baseline execution.'
          ),
      ),
      (
          'Harshinee Nadiminty',
          (
              'Evaluation metric computation (EX, Exact Set Match EM), ablation'
              ' study logging, error recovery analysis, and report'
              ' documentation.'
          ),
      ),
  ]

  for item in work_data:
    row = table_work.add_row().cells
    row[0].text = item[0]
    row[1].text = item[1]

  # REFERENCES
  add_heading('REFERENCES', 1)
  ref_p = doc.add_paragraph()
  ref_p.paragraph_format.space_after = Pt(4)
  ref_text = (
      '[1] Yu, T., Zhang, R., Yang, K., Yasunaga, M., Wang, D., Li, Z., Ma, J.,'
      ' Li, I., Yao, Q., Roman, S., Zhang, Z., & Radev, D. (2018). Spider: A'
      ' Large-Scale Human-Labeled Dataset for Complex and Cross-Domain Semantic'
      ' Parsing and Text-to-SQL Task. Proceedings of EMNLP.\n[2] Li, J., Hui,'
      ' B., Qu, G., Yang, J., Li, B., Wang, B., Qin, B., Geng, R., Huo, N.,'
      ' Zhou, X., Ma, C., Li, G., Chang, K. C. C., Huang, F., Cheng, R., & Li,'
      ' Y. (2023). Can LLM Already Serve as a Database Interface? A Big Bench'
      ' for Large-Scale Database Grounded Text-to-SQLs (BIRD).'
      ' arXiv:2305.03111.\n[3] Gao, D., Wang, H., Li, Y., Sun, X., Qian, Y.,'
      ' Ding, B., & Zhou, J. (2023). Text-to-SQL Empowered by Large Language'
      ' Models: A Benchmark Evaluation. arXiv:2308.15363.\n[4] Wang, B.,'
      ' Shin, R., Liu, X., Polozov, O., & Richardson, M. (2020). RAT-SQL:'
      ' Relation-Aware Schema Encoding and Linking for Text-to-SQL Parsers.'
      ' Proceedings of ACL.\n[5] Kambhampati, S., Valmeekam, K., Guan, L.,'
      ' Verma, M., Stechly, K., Bhambri, S., Saldyt, L., & Murthy, A. (2024).'
      ' LLMs Can\'t Plan, But Can Help Planning in LLM-Modulo Frameworks.'
      ' arXiv:2402.01817.\n[6] Guo, J., Zhan, Z., Gao, Y., Xiao, Y., Lou, J. G.,'
      ' Liu, T., & Zhang, D. (2019). Towards Complex Text-to-SQL in'
      ' Cross-Domain Database with Intermediate Representation (IRNet).'
      ' arXiv:1905.08205.\n[7] Wang, B., Wang, X., Ren, S., Ma, Q., Zhao, P., &'
      ' Liu, A. (2024). MAC-SQL: Multi-Agent Collaboration for Text-to-SQL.'
      ' Proceedings of COLING.\n[8] Zhong, V., Xiong, C., & Socher, R. (2017).'
      ' Seq2SQL: Generating Structured Queries from Natural Language Using'
      ' Reinforcement Learning. arXiv:1709.00103.\n[9] Xu, X., Liu, C., &'
      ' Song, D. (2017). SQLNet: Generating Structured Queries from Natural'
      ' Language Without Reinforcement Learning. arXiv:1711.04436.\n[10] Cao,'
      ' R., Chen, L., Chen, Z., Zhao, Y., Zhu, S., & Yu, K. (2021). LGESQL: Line'
      ' Graph Enhanced Text-to-SQL Model with Mixed Local and Non-Local'
      ' Relations. Proceedings of ACL.\n[11] Scholak, T., Schucher, N., &'
      ' Bahdanau, D. (2021). PICARD: Parsing Incrementally for Constrained'
      ' Auto-Regressive Decoding from Language Models. Proceedings of'
      ' EMNLP.\n[12] Li, H., Zhang, J., Li, C., & Chen, H. (2023). RESDSQL:'
      ' Decoupling Schema Linking and Skeleton Parsing for Text-to-SQL.'
      ' arXiv:2302.05965.\n[13] Gao, T., Wang, J., Wang, X., et al. (2023).'
      ' DAIL-SQL: Decomposed Attention-Based In-Context Learning of Text-to-SQL'
      ' with Self-Consistency. arXiv:2308.15363.'
  )
  ref_p.add_run(ref_text).font.size = Pt(9.5)

  doc.save('CSE573_Project_Proposal_Text2SQL.docx')
  print(
      'Updated proposal document successfully generated:'
      ' CSE573_Project_Proposal_Text2SQL.docx'
  )


if __name__ == '__main__':
  create_revised_proposal()