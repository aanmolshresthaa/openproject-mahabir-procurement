# frozen_string_literal: true

require "json"

module OpenProject
  module MahabirProcurement
    class AssignmentCandidates
      PAGE_SIZE = 50
      SCAN_SIZE = 100
      MAX_ASSIGNMENTS = 50
      MAX_ID = 2**63 - 1
      STAGES = %w[reviewer final_approver].freeze

      def initialize(work_package, actor)
        @work_package = work_package
        @actor = actor
      end

      def allowed?
        @actor.allowed_in_project?(:view_members, @work_package.project)
      end

      def page(query, after_id)
        scope = members.where("users.id > ?", after_id)
        if query.present?
          pattern = "%#{ActiveRecord::Base.sanitize_sql_like(query)}%"
          scope = scope.where(<<~SQL.squish, pattern, pattern)
            concat_ws(' ', users.firstname, users.lastname) ILIKE ?
            OR concat_ws(' ', users.lastname, users.firstname) ILIKE ?
          SQL
        end

        # Cap visibility checks for each response, including pages with many
        # members who lack the work-package permission.
        scanned = scope.reorder(:id).limit(SCAN_SIZE + 1).to_a
        eligible = scanned.first(SCAN_SIZE).select { |user| @work_package.visible?(user) }
        page = eligible.first(PAGE_SIZE)
        next_after_id = if eligible.size > PAGE_SIZE
                          page.last.id
                        elsif scanned.size > SCAN_SIZE
                          scanned[SCAN_SIZE - 1].id
                        end

        { candidates: page.map { |user| { id: user.id, name: user.name } }, next_after_id: next_after_id }
      end

      def validation_error(body)
        payload = JSON.parse(body)
        return unless payload.is_a?(Hash) && payload.key?("assignments")

        assignments = payload["assignments"]
        unless assignments.is_a?(Array) && assignments.size <= MAX_ASSIGNMENTS
          return "Assignments must be an array of up to #{MAX_ASSIGNMENTS} entries"
        end
        return if assignments.empty?
        return "Permission to view project members is required to select assignments" unless allowed?

        seen = {}
        assignments.each_with_index do |assignment, index|
          unless assignment.is_a?(Hash) && assignment.keys.sort == %w[stage user_id] &&
                 valid_id?(assignment["user_id"]) && STAGES.include?(assignment["stage"])
            return field_error(index, "Choose a valid user and stage")
          end

          key = [assignment["user_id"], assignment["stage"]]
          return field_error(index, "This user is already selected for this stage") if seen.key?(key)

          seen[key] = true
        end

        users = eligible_users(assignments)
        assignments.each_with_index do |assignment, index|
          unless users.key?(assignment["user_id"])
            return field_error(index, "This user is not eligible for this work package")
          end
        end
        nil
      rescue JSON::ParserError
        "Expected a valid JSON draft"
      end

      def enrich(assignments)
        users = allowed? ? eligible_users(assignments) : {}
        assignments.map do |assignment|
          id = assignment.fetch("user_id")
          user = users[id]
          assignment.merge("name" => user ? user.name : "User ##{id}", "eligible" => !user.nil?)
        end
      end

      def submission_evidence(assignments)
        return [] unless allowed?

        users = eligible_users(assignments)
        assignments.filter_map do |assignment|
          user = users[assignment.fetch("user_id")]
          next unless user

          stage = assignment.fetch("stage")
          { user_id: user.id, stage: stage, email: stage == "reviewer" ? user.mail.presence : nil }
        end
      end

      private

      def members
        @work_package.project.users.active.where.not(users: { id: @actor.id }).distinct
      end

      def eligible_users(assignments)
        ids = assignments.map { |assignment| assignment.fetch("user_id") }
        members.where(users: { id: ids }).select { |user| @work_package.visible?(user) }.index_by(&:id)
      end

      def valid_id?(id)
        id.is_a?(Integer) && id.between?(1, MAX_ID)
      end

      def field_error(index, message)
        [{ loc: ["assignments", index, "user_id"], msg: message }]
      end
    end
  end
end
