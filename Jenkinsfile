pipeline {
    agent any

    options {
        timestamps()
        disableConcurrentBuilds()
    }

    triggers {
        githubPush()
    }

    parameters {
        booleanParam(
            name: 'DEPLOY_TO_K8S',
            defaultValue: true,
            description: 'Deploy the built images to the local kind cluster after tests pass.'
        )
        string(
            name: 'KIND_CLUSTER_NAME',
            defaultValue: 'flashreserve',
            description: 'Existing local kind cluster name used when deployment is enabled.'
        )
    }

    stages {
        stage('Test') {
            steps {
                sh '''
                    set -eu
                    python3.12 --version
                    python3.12 -m venv --clear .venv-ci
                    . .venv-ci/bin/activate
                    python --version
                    python -m pip install --upgrade pip
                    python -m pip install -e '.[dev]'
                    mkdir -p reports
                    pytest --junitxml=reports/pytest.xml
                    npm --prefix frontend ci
                    npm --prefix frontend run build
                '''
            }
        }

        stage('Build Docker images') {
            steps {
                sh '''
                    set -eu
                    docker build -t flashreserve-api:${BUILD_NUMBER} .
                    docker build -t flashreserve-frontend:${BUILD_NUMBER} ./frontend
                '''
            }
        }

        stage('Deploy to local Kubernetes') {
            when {
                expression { params.DEPLOY_TO_K8S }
            }
            steps {
                sh '''
                    set -eu
                    cluster_context="kind-${KIND_CLUSTER_NAME}"
                    kubectl config get-contexts -o name | grep -Fx "$cluster_context" >/dev/null || {
                        echo "Kubernetes context $cluster_context was not found. Create the kind cluster first."
                        exit 1
                    }

                    kind load docker-image \
                        "flashreserve-api:${BUILD_NUMBER}" \
                        "flashreserve-frontend:${BUILD_NUMBER}" \
                        --name "$KIND_CLUSTER_NAME"

                    kubectl apply -f k8s/infra.yaml
                    kubectl wait --for=condition=Ready pod/postgres-0 -n flashreserve --timeout=180s

                    kubectl delete job flashreserve-migrate -n flashreserve --ignore-not-found=true
                    sed "s|flashreserve-api:local|flashreserve-api:${BUILD_NUMBER}|g" k8s/migrate.yaml \
                        | kubectl apply -f -
                    kubectl wait --for=condition=complete job/flashreserve-migrate -n flashreserve --timeout=180s

                    kubectl delete job flashreserve-seed-movies -n flashreserve --ignore-not-found=true
                    sed "s|flashreserve-api:local|flashreserve-api:${BUILD_NUMBER}|g" k8s/seed-movies.yaml \
                        | kubectl apply -f -
                    kubectl wait --for=condition=complete job/flashreserve-seed-movies -n flashreserve --timeout=180s

                    sed \
                        -e "s|flashreserve-api:local|flashreserve-api:${BUILD_NUMBER}|g" \
                        -e "s|flashreserve-frontend:local|flashreserve-frontend:${BUILD_NUMBER}|g" \
                        k8s/app.yaml | kubectl apply -f -
                    kubectl apply -f k8s/observability.yaml
                    kubectl rollout status deployment/api -n flashreserve --timeout=180s
                    kubectl rollout status deployment/frontend -n flashreserve --timeout=180s
                    kubectl rollout status deployment/worker -n flashreserve --timeout=180s
                '''
            }
        }
    }

    post {
        always {
            junit allowEmptyResults: true, testResults: 'reports/pytest.xml'
        }
    }
}
