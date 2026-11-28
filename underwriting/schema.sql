CREATE TABLE customers (
 customer_id INTEGER PRIMARY KEY, first_name VARCHAR NOT NULL, last_name VARCHAR NOT NULL,
 date_of_birth DATE NOT NULL, country VARCHAR NOT NULL, region VARCHAR NOT NULL, created_at TIMESTAMP NOT NULL
);
CREATE TABLE agencies (
 agency_id INTEGER PRIMARY KEY, agency_name VARCHAR NOT NULL, agency_type VARCHAR NOT NULL,
 country VARCHAR NOT NULL, status VARCHAR NOT NULL
);
CREATE TABLE distribution_agents (
 agent_id INTEGER PRIMARY KEY, agency_id INTEGER NOT NULL REFERENCES agencies(agency_id),
 agent_name VARCHAR NOT NULL, agent_type VARCHAR NOT NULL, registration_date DATE NOT NULL,
 region VARCHAR NOT NULL, status VARCHAR NOT NULL
);
CREATE TABLE distribution_channels (
 channel_id INTEGER PRIMARY KEY, channel_name VARCHAR NOT NULL UNIQUE
);
CREATE TABLE insurance_products (
 product_id INTEGER PRIMARY KEY, product_name VARCHAR NOT NULL UNIQUE, product_type VARCHAR NOT NULL,
 market VARCHAR NOT NULL, status VARCHAR NOT NULL
);
CREATE TABLE applications (
 application_id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
 product_id INTEGER NOT NULL REFERENCES insurance_products(product_id),
 agent_id INTEGER REFERENCES distribution_agents(agent_id),
 channel_id INTEGER NOT NULL REFERENCES distribution_channels(channel_id),
 submission_date TIMESTAMP NOT NULL, sum_assured DECIMAL(14,2) NOT NULL CHECK (sum_assured > 0),
 policy_term INTEGER NOT NULL CHECK (policy_term > 0), currency VARCHAR NOT NULL CHECK (length(currency)=3),
 application_status VARCHAR NOT NULL CHECK (application_status IN ('open','completed','withdrawn')),
 previous_application_id INTEGER REFERENCES applications(application_id), completed_at TIMESTAMP,
 CHECK (previous_application_id IS NULL OR previous_application_id <> application_id),
 CHECK (completed_at IS NULL OR completed_at >= submission_date),
 CHECK ((application_status = 'completed') = (completed_at IS NOT NULL))
);
CREATE TABLE rule_sets (
 rule_set_id VARCHAR PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES insurance_products(product_id),
 rule_set_name VARCHAR NOT NULL, version INTEGER NOT NULL CHECK (version > 0),
 effective_from DATE NOT NULL, effective_to DATE, status VARCHAR NOT NULL, aggregation_config JSON NOT NULL,
 UNIQUE (product_id, version), CHECK (effective_to IS NULL OR effective_to > effective_from)
);
CREATE TABLE rules (
 rule_id VARCHAR PRIMARY KEY, logical_rule_id VARCHAR NOT NULL, rule_name VARCHAR NOT NULL,
 rule_category VARCHAR NOT NULL, rule_description VARCHAR NOT NULL,
 version INTEGER NOT NULL CHECK (version > 0), root_node_id VARCHAR NOT NULL, status VARCHAR NOT NULL,
 UNIQUE (logical_rule_id, version)
);
CREATE TABLE rule_set_members (
 rule_set_id VARCHAR REFERENCES rule_sets(rule_set_id), rule_id VARCHAR REFERENCES rules(rule_id),
 execution_order INTEGER NOT NULL CHECK (execution_order > 0), activation_condition JSON,
 PRIMARY KEY (rule_set_id, rule_id), UNIQUE (rule_set_id, execution_order)
);
CREATE TABLE questions (
 question_id VARCHAR PRIMARY KEY, logical_question_id VARCHAR NOT NULL, question_text VARCHAR NOT NULL,
 question_category VARCHAR NOT NULL, response_type VARCHAR NOT NULL
 CHECK (response_type IN ('boolean','numeric','text','single','multi')),
 version INTEGER NOT NULL CHECK (version>0), validation_config JSON NOT NULL,
 UNIQUE (logical_question_id, version)
);
CREATE TABLE question_options (
 option_id VARCHAR PRIMARY KEY, question_id VARCHAR NOT NULL REFERENCES questions(question_id),
 option_value VARCHAR NOT NULL, display_label VARCHAR NOT NULL,
 UNIQUE (question_id, option_value), UNIQUE (question_id, option_id)
);
CREATE TABLE decision_tree_nodes (
 node_id VARCHAR PRIMARY KEY, rule_id VARCHAR NOT NULL REFERENCES rules(rule_id),
 node_type VARCHAR NOT NULL CHECK (node_type IN ('question','condition','calculation','outcome')),
 question_id VARCHAR REFERENCES questions(question_id), expression JSON, outcome_action VARCHAR,
 outcome_parameters JSON, UNIQUE (rule_id, node_id), UNIQUE (node_id, question_id),
 CHECK ((node_type = 'question') = (question_id IS NOT NULL)),
 CHECK ((node_type = 'outcome') = (outcome_action IS NOT NULL)),
 CHECK (outcome_action IN ('continue','standard','rated','refer','decline','postpone'))
);
CREATE TABLE decision_tree_edges (
 edge_id VARCHAR PRIMARY KEY, rule_id VARCHAR NOT NULL,
 source_node_id VARCHAR NOT NULL, target_node_id VARCHAR NOT NULL, condition_expression JSON,
 priority INTEGER NOT NULL CHECK (priority > 0), is_default BOOLEAN NOT NULL,
 FOREIGN KEY (rule_id, source_node_id) REFERENCES decision_tree_nodes(rule_id, node_id),
 FOREIGN KEY (rule_id, target_node_id) REFERENCES decision_tree_nodes(rule_id, node_id),
 UNIQUE (source_node_id, priority), UNIQUE (rule_id, source_node_id, edge_id),
 CHECK (is_default = (condition_expression IS NULL))
);
CREATE TABLE underwriting_runs (
 run_id INTEGER PRIMARY KEY, application_id INTEGER NOT NULL REFERENCES applications(application_id),
 rule_set_id VARCHAR NOT NULL REFERENCES rule_sets(rule_set_id),
 run_number INTEGER NOT NULL CHECK (run_number > 0), started_at TIMESTAMP NOT NULL,
 completed_at TIMESTAMP, execution_status VARCHAR NOT NULL CHECK (execution_status IN ('completed','incomplete')),
 UNIQUE (application_id, run_number), UNIQUE (application_id, run_id),
 CHECK (completed_at IS NULL OR completed_at >= started_at),
 CHECK ((execution_status='completed') = (completed_at IS NOT NULL))
);
CREATE TABLE application_responses (
 response_id BIGINT PRIMARY KEY, application_id INTEGER NOT NULL, run_id INTEGER NOT NULL,
 question_id VARCHAR NOT NULL, node_id VARCHAR NOT NULL, option_id VARCHAR,
 response_value JSON, answered_at TIMESTAMP, response_sequence INTEGER NOT NULL CHECK (response_sequence > 0),
 FOREIGN KEY (application_id, run_id) REFERENCES underwriting_runs(application_id, run_id),
 FOREIGN KEY (node_id, question_id) REFERENCES decision_tree_nodes(node_id, question_id),
 FOREIGN KEY (question_id, option_id) REFERENCES question_options(question_id, option_id),
 UNIQUE (run_id, response_sequence), CHECK ((response_value IS NULL) = (answered_at IS NULL)),
 CHECK (option_id IS NULL OR answered_at IS NOT NULL)
);
CREATE TABLE rule_execution_events (
 event_id BIGINT PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES underwriting_runs(run_id),
 rule_id VARCHAR NOT NULL, node_id VARCHAR NOT NULL, selected_edge_id VARCHAR,
 execution_sequence INTEGER NOT NULL CHECK (execution_sequence > 0), result JSON NOT NULL,
 referral_reason_code VARCHAR, execution_timestamp TIMESTAMP NOT NULL,
 FOREIGN KEY (rule_id, node_id) REFERENCES decision_tree_nodes(rule_id, node_id),
 FOREIGN KEY (rule_id, node_id, selected_edge_id) REFERENCES decision_tree_edges(rule_id, source_node_id, edge_id),
 UNIQUE (run_id, execution_sequence)
);
CREATE TABLE automated_decisions (
 automated_decision_id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL UNIQUE, application_id INTEGER NOT NULL,
 decision VARCHAR NOT NULL CHECK (decision IN ('standard','rated','refer','decline','postpone')),
 premium_loading_pct INTEGER NOT NULL CHECK (premium_loading_pct BETWEEN 0 AND 300),
 exclusion_details JSON, decision_timestamp TIMESTAMP NOT NULL,
 FOREIGN KEY (application_id, run_id) REFERENCES underwriting_runs(application_id, run_id),
 CHECK ((decision='rated') = (premium_loading_pct>0))
);
CREATE TABLE final_underwriting_decisions (
 final_decision_id INTEGER PRIMARY KEY, application_id INTEGER NOT NULL, run_id INTEGER NOT NULL UNIQUE,
 decision VARCHAR NOT NULL CHECK (decision IN ('standard','rated','decline','postpone')),
 premium_loading_pct INTEGER NOT NULL CHECK (premium_loading_pct BETWEEN 0 AND 300),
 final_premium DECIMAL(14,2) CHECK (final_premium >= 0), exclusion_details JSON,
 decision_source VARCHAR NOT NULL CHECK (decision_source IN ('automated','manual')),
 decision_timestamp TIMESTAMP NOT NULL,
 FOREIGN KEY (application_id, run_id) REFERENCES underwriting_runs(application_id, run_id),
 CHECK ((decision='rated') = (premium_loading_pct>0))
);
CREATE VIEW latest_runs AS
 SELECT * FROM underwriting_runs
 QUALIFY row_number() OVER (PARTITION BY application_id ORDER BY run_number DESC)=1;
CREATE VIEW referral_cohort AS
 SELECT a.application_id, a.product_id, a.channel_id, a.submission_date, r.run_id,
        f.decision AS final_decision, f.premium_loading_pct
 FROM latest_runs r JOIN applications a USING(application_id)
 JOIN automated_decisions d ON d.run_id=r.run_id AND d.decision='refer'
 LEFT JOIN final_underwriting_decisions f ON f.run_id=r.run_id AND f.decision_source='manual'
 WHERE a.application_status <> 'withdrawn';
CREATE VIEW stp_eligible AS
 SELECT a.application_id, a.product_id, a.channel_id, a.submission_date,
        f.decision_source='automated' AND NOT EXISTS (
          SELECT 1 FROM final_underwriting_decisions prior
          WHERE prior.application_id=a.application_id AND prior.decision_source='manual'
        ) AS stp
 FROM applications a JOIN latest_runs r USING(application_id)
 JOIN final_underwriting_decisions f ON f.run_id=r.run_id
 WHERE a.application_status='completed' AND r.execution_status='completed';
