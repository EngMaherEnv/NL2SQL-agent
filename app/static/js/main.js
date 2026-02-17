document.addEventListener('DOMContentLoaded', () => {
    const chatForm = document.getElementById('chat-form');
    const userInput = document.getElementById('user-input');
    const chatContainer = document.getElementById('chat-container');
    const sendBtn = document.getElementById('send-btn');
    const newChatBtn = document.getElementById('new-chat-btn');

    // Modal elements
    const modal = document.getElementById('table-modal');
    const closeModalBtn = document.querySelector('.close-modal');
    const fullTable = document.getElementById('full-table');
    const totalRowsInfo = document.getElementById('total-rows-info');

    // Sidebar elements
    const sidebar = document.getElementById('process-sidebar');
    const closeSidebarBtn = document.getElementById('close-sidebar');
    const sidebarContent = document.getElementById('sidebar-content');
    const sidebarOverlay = document.getElementById('sidebar-overlay');

    let isProcessing = false;
    let sessionId = null;
    let lastMessage = '';
    let currentPage = 1;
    let totalPages = 1;

    marked.setOptions({ breaks: true, gfm: true });

    function scrollToBottom() {
        chatContainer.scrollTop = chatContainer.scrollHeight;
    }

    // --- Message Rendering ---

    function addMessage(content, role, data = {}) {
        const messageDiv = document.createElement('div');
        messageDiv.className = `message ${role}`;

        // Avatar
        const avatar = document.createElement('div');
        avatar.className = 'msg-avatar';
        avatar.textContent = role === 'assistant' ? 'AI' : 'You';

        // Body
        const body = document.createElement('div');
        body.className = 'msg-body';

        // Content
        const contentDiv = document.createElement('div');
        contentDiv.className = 'content';

        if (role === 'assistant') {
            contentDiv.innerHTML = marked.parse(content);
        } else {
            contentDiv.textContent = content;
        }
        body.appendChild(contentDiv);

        // For assistant messages: add SQL block and action buttons
        if (role === 'assistant' && data.generated_sql) {
            // Inline SQL block
            const sqlBlock = document.createElement('div');
            sqlBlock.className = 'sql-inline';

            const sqlHeader = document.createElement('div');
            sqlHeader.className = 'sql-inline-header';

            const sqlLabel = document.createElement('span');
            sqlLabel.className = 'sql-label';
            sqlLabel.textContent = 'SQL Query';

            const copyBtn = document.createElement('button');
            copyBtn.className = 'copy-btn';
            copyBtn.textContent = 'Copy';
            copyBtn.onclick = () => copyToClipboard(data.generated_sql, copyBtn);

            sqlHeader.appendChild(sqlLabel);
            sqlHeader.appendChild(copyBtn);

            const sqlCode = document.createElement('code');
            sqlCode.textContent = data.generated_sql;

            sqlBlock.appendChild(sqlHeader);
            sqlBlock.appendChild(sqlCode);
            body.appendChild(sqlBlock);
        }

        // Action buttons row
        if (role === 'assistant' && (data.step_details || data.steps)) {
            const actionsRow = document.createElement('div');
            actionsRow.className = 'msg-actions';

            // View Pipeline button
            const hasDetails = data.step_details && data.step_details.length > 0;
            const hasSteps = data.steps && data.steps.length > 0;

            if (hasDetails || hasSteps) {
                const pipelineBtn = document.createElement('button');
                pipelineBtn.className = 'action-btn';
                pipelineBtn.innerHTML = `
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                        <polyline points="22 12 18 12 15 21 9 3 6 12 2 12"></polyline>
                    </svg>
                    View Pipeline
                `;
                pipelineBtn.onclick = () => openSidebar(data);
                actionsRow.appendChild(pipelineBtn);
            }

            // Complexity badge
            if (data.query_complexity) {
                const badge = document.createElement('span');
                badge.className = `complexity-badge ${data.query_complexity.toLowerCase()}`;
                badge.textContent = data.query_complexity;
                actionsRow.appendChild(badge);
            }

            if (actionsRow.children.length > 0) {
                body.appendChild(actionsRow);
            }
        }

        messageDiv.appendChild(avatar);
        messageDiv.appendChild(body);
        chatContainer.appendChild(messageDiv);
        scrollToBottom();

        return body;
    }

    function addTypingIndicator() {
        const messageDiv = document.createElement('div');
        messageDiv.className = 'message assistant';
        messageDiv.id = 'typing-indicator';

        const avatar = document.createElement('div');
        avatar.className = 'msg-avatar';
        avatar.textContent = 'AI';

        const body = document.createElement('div');
        body.className = 'msg-body';

        const contentDiv = document.createElement('div');
        contentDiv.className = 'content';

        const dots = document.createElement('div');
        dots.className = 'typing-indicator';
        dots.innerHTML = '<span></span><span></span><span></span>';

        contentDiv.appendChild(dots);
        body.appendChild(contentDiv);
        messageDiv.appendChild(avatar);
        messageDiv.appendChild(body);
        chatContainer.appendChild(messageDiv);
        scrollToBottom();

        return messageDiv;
    }

    function removeTypingIndicator() {
        const indicator = document.getElementById('typing-indicator');
        if (indicator) indicator.remove();
    }

    // --- Table Rendering ---

    function renderTablePreview(data, container) {
        if (!data || data.length === 0) return;

        const tableContainer = document.createElement('div');
        tableContainer.className = 'table-preview-container';

        const table = document.createElement('table');
        const thead = document.createElement('thead');
        const tbody = document.createElement('tbody');

        const headers = Object.keys(data[0]);

        const headerRow = document.createElement('tr');
        headers.forEach(header => {
            const th = document.createElement('th');
            th.textContent = header;
            headerRow.appendChild(th);
        });
        thead.appendChild(headerRow);

        data.slice(0, 5).forEach(row => {
            const tr = document.createElement('tr');
            headers.forEach(header => {
                const td = document.createElement('td');
                td.textContent = row[header] !== null ? row[header] : '';
                tr.appendChild(td);
            });
            tbody.appendChild(tr);
        });

        table.appendChild(thead);
        table.appendChild(tbody);
        tableContainer.appendChild(table);

        if (data.length > 5) {
            const expandBtn = document.createElement('button');
            expandBtn.className = 'expand-btn';
            expandBtn.textContent = `Show All Results (${data.length} rows)`;
            expandBtn.onclick = () => {
                currentPage = 1;
                showFullTable(headers, data);
            };
            tableContainer.appendChild(expandBtn);
        }

        container.appendChild(tableContainer);
        scrollToBottom();
    }

    function renderSuggestions(suggestions, container) {
        const suggestionsDiv = document.createElement('div');
        suggestionsDiv.className = 'suggestions-container';

        // Label
        const label = document.createElement('div');
        label.className = 'suggestions-label';
        label.textContent = 'Suggested questions';
        suggestionsDiv.appendChild(label);

        // Chips wrapper
        const chipsDiv = document.createElement('div');
        chipsDiv.className = 'suggestions-chips';

        suggestions.forEach(question => {
            const chip = document.createElement('button');
            chip.className = 'suggestion-chip';
            chip.textContent = question;
            chip.onclick = () => {
                if (isProcessing) return;
                userInput.value = question;
                chatForm.dispatchEvent(new Event('submit'));
            };
            chipsDiv.appendChild(chip);
        });

        suggestionsDiv.appendChild(chipsDiv);
        container.appendChild(suggestionsDiv);
        scrollToBottom();
    }

    function showFullTable(headers, data) {
        fullTable.innerHTML = '';

        const thead = document.createElement('thead');
        const tbody = document.createElement('tbody');

        const headerRow = document.createElement('tr');
        headers.forEach(header => {
            const th = document.createElement('th');
            th.textContent = header;
            headerRow.appendChild(th);
        });
        thead.appendChild(headerRow);

        data.forEach(row => {
            const tr = document.createElement('tr');
            headers.forEach(header => {
                const td = document.createElement('td');
                td.textContent = row[header] !== null ? row[header] : '';
                tr.appendChild(td);
            });
            tbody.appendChild(tr);
        });

        fullTable.appendChild(thead);
        fullTable.appendChild(tbody);
        updatePaginationInfo();
        modal.style.display = 'block';
    }

    function updatePaginationInfo() {
        totalRowsInfo.innerHTML = `
            <span>Page ${currentPage} of ${totalPages}</span>
            <div class="pagination-controls">
                <button id="prev-btn" ${currentPage === 1 ? 'disabled' : ''}>Previous</button>
                <button id="next-btn" ${currentPage >= totalPages ? 'disabled' : ''}>Next</button>
            </div>
        `;
        document.getElementById('prev-btn').onclick = () => loadPage(currentPage - 1);
        document.getElementById('next-btn').onclick = () => loadPage(currentPage + 1);
    }

    async function loadPage(page) {
        if (page < 1 || page > totalPages) return;
        currentPage = page;
        await sendMessage(lastMessage, page, true);
    }

    // --- Sidebar / Pipeline Viewer ---

    function openSidebar(data) {
        sidebarContent.innerHTML = '';

        const stepDetails = data.step_details;
        const steps = data.steps;
        const complexity = data.query_complexity;

        // Complexity banner
        if (complexity) {
            const banner = document.createElement('div');
            banner.className = `complexity-banner ${complexity.toLowerCase()}`;
            const isComplex = complexity.toLowerCase() === 'complex';
            banner.innerHTML = `
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                    ${isComplex
                        ? '<path d="M12 2L2 7l10 5 10-5-10-5z"></path><path d="M2 17l10 5 10-5"></path><path d="M2 12l10 5 10-5"></path>'
                        : '<polyline points="20 6 9 17 4 12"></polyline>'
                    }
                </svg>
                ${isComplex ? 'Multi-step Query Pipeline' : 'Simple Query'}
            `;
            sidebarContent.appendChild(banner);
        }

        // Rephrased question card
        if (data.rephrased_question && data.original_question) {
            const rephraseCard = document.createElement('div');
            rephraseCard.className = 'rephrase-card';
            rephraseCard.innerHTML = `
                <div class="rephrase-label">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                        <path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"></path>
                    </svg>
                    Question Rephrased
                </div>
                <div class="rephrase-original"><strong>Original:</strong> ${data.original_question}</div>
                <div class="rephrase-arrow">
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                        <line x1="12" y1="5" x2="12" y2="19"></line>
                        <polyline points="19 12 12 19 5 12"></polyline>
                    </svg>
                </div>
                <div class="rephrase-result"><strong>Understood as:</strong> ${data.rephrased_question}</div>
            `;
            sidebarContent.appendChild(rephraseCard);
        }

        // Chat History card
        if (data.chat_history_used && data.chat_history_used !== 'No previous history.') {
            const historyCard = document.createElement('div');
            historyCard.className = 'history-card';

            const historyHeader = document.createElement('div');
            historyHeader.className = 'history-header';
            historyHeader.innerHTML = `
                <div class="history-label">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                        <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path>
                    </svg>
                    Chat History Used
                </div>
                <div class="history-chevron">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                        <polyline points="6 9 12 15 18 9"></polyline>
                    </svg>
                </div>
            `;

            const historyBody = document.createElement('div');
            historyBody.className = 'history-body';
            historyBody.textContent = data.chat_history_used;

            historyHeader.onclick = () => {
                historyBody.classList.toggle('open');
                historyHeader.querySelector('.history-chevron').classList.toggle('open');
            };

            historyCard.appendChild(historyHeader);
            historyCard.appendChild(historyBody);
            sidebarContent.appendChild(historyCard);
        }

        // Query Planner card
        if (data.query_plan && data.query_plan.length > 0) {
            const plannerCard = document.createElement('div');
            plannerCard.className = 'planner-card';

            const plannerLabel = document.createElement('div');
            plannerLabel.className = 'planner-label';
            plannerLabel.innerHTML = `
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                    <path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"></path>
                    <path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"></path>
                </svg>
                Query Planner (${data.query_plan.length} step${data.query_plan.length > 1 ? 's' : ''})
            `;
            plannerCard.appendChild(plannerLabel);

            data.query_plan.forEach((step, idx) => {
                const stepEl = document.createElement('div');
                stepEl.className = 'planner-step';

                const stepNum = document.createElement('span');
                stepNum.className = 'planner-step-num';
                stepNum.textContent = step.step_number || (idx + 1);

                const stepInfo = document.createElement('div');
                stepInfo.className = 'planner-step-info';

                const descEl = document.createElement('div');
                descEl.className = 'planner-step-desc';
                descEl.textContent = step.description;

                stepInfo.appendChild(descEl);

                if (step.sql_hint) {
                    const hintEl = document.createElement('div');
                    hintEl.className = 'planner-step-hint';
                    hintEl.textContent = step.sql_hint;
                    stepInfo.appendChild(hintEl);
                }

                if (step.depends_on && step.depends_on.length > 0) {
                    const depsEl = document.createElement('div');
                    depsEl.className = 'planner-step-deps';
                    depsEl.textContent = `Depends on: Step ${step.depends_on.join(', ')}`;
                    stepInfo.appendChild(depsEl);
                }

                stepEl.appendChild(stepNum);
                stepEl.appendChild(stepInfo);
                plannerCard.appendChild(stepEl);
            });

            sidebarContent.appendChild(plannerCard);
        }

        // If we have detailed step information (step_details from API)
        if (stepDetails && stepDetails.length > 0) {
            const timeline = document.createElement('div');
            timeline.className = 'timeline';

            stepDetails.forEach((step, index) => {
                const timelineStep = document.createElement('div');
                timelineStep.className = 'timeline-step';

                // Timeline dot
                const dot = document.createElement('div');
                dot.className = 'timeline-dot success';
                timelineStep.appendChild(dot);

                // Step card
                const card = document.createElement('div');
                card.className = 'step-card';

                // Step header (clickable to expand)
                const header = document.createElement('div');
                header.className = 'step-header';

                const headerLeft = document.createElement('div');
                headerLeft.className = 'step-header-left';

                const stepNum = document.createElement('div');
                stepNum.className = 'step-number';
                stepNum.textContent = step.step_number;

                const stepDesc = document.createElement('div');
                stepDesc.className = 'step-desc';
                stepDesc.textContent = step.description;

                headerLeft.appendChild(stepNum);
                headerLeft.appendChild(stepDesc);

                const chevron = document.createElement('div');
                chevron.className = 'step-chevron';
                chevron.innerHTML = `
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                        <polyline points="6 9 12 15 18 9"></polyline>
                    </svg>
                `;

                header.appendChild(headerLeft);
                header.appendChild(chevron);

                // Step detail (expandable)
                const detail = document.createElement('div');
                detail.className = 'step-detail';

                // SQL section
                if (step.sql) {
                    const sqlSection = document.createElement('div');
                    sqlSection.className = 'step-sql';

                    const sqlLabel = document.createElement('div');
                    sqlLabel.className = 'step-sql-label';
                    sqlLabel.textContent = 'SQL Query';

                    sqlSection.appendChild(sqlLabel);
                    sqlSection.appendChild(document.createTextNode(step.sql));
                    detail.appendChild(sqlSection);
                }

                // Results section
                if (step.rows && step.rows.length > 0 && step.column_names && step.column_names.length > 0) {
                    const resultsSection = document.createElement('div');
                    resultsSection.className = 'step-results';

                    const resultsLabel = document.createElement('div');
                    resultsLabel.className = 'step-results-label';
                    resultsLabel.textContent = `Results (${step.row_count} row${step.row_count !== 1 ? 's' : ''})`;

                    const miniTable = document.createElement('table');
                    miniTable.className = 'step-mini-table';

                    // Table header
                    const miniThead = document.createElement('thead');
                    const miniHeaderRow = document.createElement('tr');
                    step.column_names.forEach(col => {
                        const th = document.createElement('th');
                        th.textContent = col;
                        miniHeaderRow.appendChild(th);
                    });
                    miniThead.appendChild(miniHeaderRow);

                    // Table body (max 10 rows in sidebar)
                    const miniTbody = document.createElement('tbody');
                    step.rows.slice(0, 10).forEach(row => {
                        const tr = document.createElement('tr');
                        step.column_names.forEach(col => {
                            const td = document.createElement('td');
                            td.textContent = row[col] !== null && row[col] !== undefined ? row[col] : '';
                            tr.appendChild(td);
                        });
                        miniTbody.appendChild(tr);
                    });

                    miniTable.appendChild(miniThead);
                    miniTable.appendChild(miniTbody);

                    resultsSection.appendChild(resultsLabel);
                    resultsSection.appendChild(miniTable);

                    if (step.row_count > 10) {
                        const rowCount = document.createElement('div');
                        rowCount.className = 'step-row-count';
                        rowCount.textContent = `Showing 10 of ${step.row_count} rows`;
                        resultsSection.appendChild(rowCount);
                    }

                    detail.appendChild(resultsSection);
                }

                // Toggle expand/collapse
                header.onclick = () => {
                    detail.classList.toggle('open');
                    chevron.classList.toggle('open');
                };

                card.appendChild(header);
                card.appendChild(detail);
                timelineStep.appendChild(card);
                timeline.appendChild(timelineStep);
            });

            sidebarContent.appendChild(timeline);
        }
        // Fallback: show basic step logs if no step_details
        else if (steps && steps.length > 0) {
            steps.forEach(step => {
                const logItem = document.createElement('div');
                logItem.className = 'log-item';

                if (step.toLowerCase().includes('error') || step.toLowerCase().includes('failed')) {
                    logItem.classList.add('error');
                } else if (step.toLowerCase().includes('success') || step.toLowerCase().includes('valid') || step.toLowerCase().includes('complete')) {
                    logItem.classList.add('success');
                }

                logItem.textContent = step;
                sidebarContent.appendChild(logItem);
            });
        } else {
            const empty = document.createElement('div');
            empty.className = 'log-item';
            empty.textContent = 'No pipeline details available for this query.';
            sidebarContent.appendChild(empty);
        }

        sidebar.classList.add('open');
        sidebarOverlay.classList.add('active');
    }

    function closeSidebar() {
        sidebar.classList.remove('open');
        sidebarOverlay.classList.remove('active');
    }

    closeSidebarBtn.onclick = closeSidebar;
    sidebarOverlay.onclick = closeSidebar;

    // --- Copy to Clipboard ---

    function copyToClipboard(text, btn) {
        navigator.clipboard.writeText(text).then(() => {
            const original = btn.textContent;
            btn.textContent = 'Copied!';
            setTimeout(() => { btn.textContent = original; }, 1500);
        }).catch(() => {
            // Fallback for older browsers
            const textarea = document.createElement('textarea');
            textarea.value = text;
            document.body.appendChild(textarea);
            textarea.select();
            document.execCommand('copy');
            document.body.removeChild(textarea);
            const original = btn.textContent;
            btn.textContent = 'Copied!';
            setTimeout(() => { btn.textContent = original; }, 1500);
        });
    }

    // --- Modal ---

    closeModalBtn.onclick = () => { modal.style.display = 'none'; };
    window.onclick = (event) => {
        if (event.target === modal) {
            modal.style.display = 'none';
        }
    };

    // --- New Chat ---

    newChatBtn.onclick = () => {
        sessionId = null;
        lastMessage = '';
        currentPage = 1;
        totalPages = 1;

        // Clear chat except the welcome message
        chatContainer.innerHTML = `
            <div class="message assistant">
                <div class="msg-avatar">AI</div>
                <div class="msg-body">
                    <div class="content">
                        <p>Hello! I'm your car rental assistant. Ask me anything about our fleet, rentals, branches, or customers.</p>
                    </div>
                </div>
            </div>
        `;
    };

    // --- Form Submission ---

    chatForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const message = userInput.value.trim();
        if (!message || isProcessing) return;

        lastMessage = message;
        currentPage = 1;

        addMessage(message, 'user');
        userInput.value = '';

        await sendMessage(message, 1, false);
    });

    // --- API Communication ---

    async function sendMessage(message, page, isPaginationRequest) {
        userInput.disabled = true;
        sendBtn.disabled = true;
        isProcessing = true;

        let typingDiv;
        if (!isPaginationRequest) {
            typingDiv = addTypingIndicator();
        } else {
            fullTable.style.opacity = '0.5';
        }

        try {
            const response = await fetch('/api/chat', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    message: message,
                    session_id: sessionId,
                    page: page,
                    page_size: 10
                })
            });

            const data = await response.json();

            if (data.session_id) sessionId = data.session_id;

            if (response.ok) {
                totalPages = data.total_pages;
                currentPage = data.current_page;

                if (!isPaginationRequest) {
                    removeTypingIndicator();

                    const body = addMessage(data.markdown_answer, 'assistant', {
                        generated_sql: data.generated_sql,
                        steps: data.steps,
                        step_details: data.step_details,
                        query_complexity: data.query_complexity,
                        original_question: data.original_question,
                        rephrased_question: data.rephrased_question,
                        chat_history_used: data.chat_history_used,
                        query_plan: data.query_plan
                    });

                    // Add table preview if results exist
                    if (data.table_full && data.table_full.length > 0) {
                        renderTablePreview(data.table_full, body);
                    }

                    // Add suggested follow-up questions
                    if (data.suggested_questions && data.suggested_questions.length > 0) {
                        renderSuggestions(data.suggested_questions, body);
                    }
                } else {
                    if (data.table_full && data.table_full.length > 0) {
                        const headers = Object.keys(data.table_full[0]);
                        showFullTable(headers, data.table_full);
                    }
                    fullTable.style.opacity = '1';
                }
            } else {
                removeTypingIndicator();
                if (!isPaginationRequest) {
                    addMessage(`Error: ${data.detail || 'Something went wrong.'}`, 'assistant');
                } else {
                    alert(`Error loading page: ${data.detail}`);
                }
            }
        } catch (error) {
            removeTypingIndicator();
            if (!isPaginationRequest) {
                addMessage(`Connection error: ${error.message}`, 'assistant');
            } else {
                alert(`Connection error: ${error.message}`);
            }
        } finally {
            isProcessing = false;
            userInput.disabled = false;
            sendBtn.disabled = false;
            if (!isPaginationRequest) userInput.focus();
        }
    }

    // Focus input on load
    userInput.focus();
});
